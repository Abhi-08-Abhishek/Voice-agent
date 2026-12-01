from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_roles
from app.core.config import Settings, get_settings
from app.core.exceptions import ConflictError, NotFoundError
from app.db.models.call import CallSession, ToolExecution
from app.db.models.identity import User
from app.db.session import get_db_session
from app.repositories.identity_repo import IdentityRepository
from app.schemas.tool import (
    AgentToolPermissionOut,
    AgentToolPermissionsUpdate,
    McpDiscoveryResponse,
    ToolApprovalDecision,
    ToolApprovalOut,
)
from app.services.chat_tool_bridge import ChatToolRegistry
from app.services.knowledge_service import KnowledgeService
from app.services.mcp_service import McpIntegrationService
from app.services.memory_service import MemoryService

router = APIRouter(tags=["MCP Tools & Agent Permissions"])


@router.get("/tool-executions/pending", response_model=list[ToolApprovalOut])
async def list_pending_tool_actions(
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> list[ToolExecution]:
    cutoff = datetime.now(UTC) - timedelta(minutes=settings.tool_approval_minutes)
    await session.execute(
        update(ToolExecution)
        .where(
            ToolExecution.organization_id == current_user.organization_id,
            ToolExecution.status.in_(["approval_pending", "approved"]),
            ToolExecution.executed_at < cutoff,
        )
        .values(status="expired")
    )
    await session.commit()
    return list(
        (
            await session.scalars(
                select(ToolExecution)
                .where(
                    ToolExecution.organization_id == current_user.organization_id,
                    ToolExecution.status == "approval_pending",
                )
                .order_by(ToolExecution.executed_at)
                .limit(100)
            )
        ).all()
    )


@router.post("/tool-executions/{execution_id}/decision", response_model=ToolApprovalOut)
async def decide_tool_action(
    execution_id: uuid.UUID,
    payload: ToolApprovalDecision,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> ToolExecution:
    action = await session.scalar(
        select(ToolExecution)
        .where(
            ToolExecution.id == execution_id,
            ToolExecution.organization_id == current_user.organization_id,
        )
        .with_for_update()
    )
    if action is None:
        raise NotFoundError("Pending action not found")
    if action.status != "approval_pending":
        raise ConflictError("This action has already been decided")
    if action.executed_at < datetime.now(UTC) - timedelta(minutes=settings.tool_approval_minutes):
        action.status = "expired"
        await session.commit()
        raise ConflictError("This approval request has expired")
    action.status = "approved" if payload.approve else "rejected"
    IdentityRepository(session).add_audit_event(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action=f"tool.{action.status}",
        resource_type="tool_execution",
        resource_id=str(action.id),
    )
    await session.commit()
    if payload.approve:
        call = await session.get(CallSession, action.call_session_id)
        async with ChatToolRegistry(
            session=session,
            settings=settings,
            organization_id=current_user.organization_id,
            agent_id=call.agent_id,
            call_session=call,
            lead_id=call.lead_id,
            phone_e164=None,
            kb_service=KnowledgeService(session, settings),
            memory_service=MemoryService(session, settings),
        ) as registry:
            result, trace = await registry.execute(
                action.tool_name, action.arguments_json, approval_id=action.id
            )
            if trace.status == "blocked":
                action.status = "blocked"
                import json

                action.result_json = json.loads(result)
                await session.commit()
    await session.refresh(action)
    return action


@router.get("/integrations/mcp/{provider_id}/tools", response_model=McpDiscoveryResponse)
async def discover_mcp_tools(
    provider_id: uuid.UUID,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> McpDiscoveryResponse:
    """Connect to an encrypted tenant MCP provider and discover its callable tools."""
    service = McpIntegrationService(session, settings)
    return await service.discover_tools(current_user.organization_id, provider_id)


@router.get("/agents/{agent_id}/tools", response_model=list[AgentToolPermissionOut])
async def list_agent_tool_permissions(
    agent_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> list[AgentToolPermissionOut]:
    service = McpIntegrationService(session, settings)
    return await service.list_agent_permissions(current_user.organization_id, agent_id)


@router.put("/agents/{agent_id}/tools", response_model=list[AgentToolPermissionOut])
async def set_agent_tool_permissions(
    agent_id: uuid.UUID,
    payload: AgentToolPermissionsUpdate,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> list[AgentToolPermissionOut]:
    service = McpIntegrationService(session, settings)
    return await service.replace_agent_permissions(
        current_user.organization_id, agent_id, payload.tools
    )
