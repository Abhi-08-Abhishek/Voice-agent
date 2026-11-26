from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_roles
from app.core.config import Settings, get_settings
from app.db.models.identity import User
from app.db.session import get_db_session
from app.schemas.tool import (
    AgentToolPermissionOut,
    AgentToolPermissionsUpdate,
    McpDiscoveryResponse,
)
from app.services.mcp_service import McpIntegrationService

router = APIRouter(tags=["MCP Tools & Agent Permissions"])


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
