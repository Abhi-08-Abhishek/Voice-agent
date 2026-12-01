from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_roles
from app.core.config import Settings, get_settings
from app.db.models.identity import User
from app.db.session import get_db_session
from app.schemas.call import (
    ChatCardOut,
    SandboxChatOut,
    SandboxChatRequest,
    SandboxSessionOut,
    SandboxSessionRequest,
    ToolExecutionTraceOut,
)
from app.services.agent_chat_service import AgentChatService
from app.services.sandbox_service import SandboxService

router = APIRouter(prefix="/sandbox", tags=["WebRTC Sandbox"])


@router.post("/chat", response_model=SandboxChatOut)
async def run_sandbox_chat_turn(
    payload: SandboxChatRequest,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> SandboxChatOut:
    """Test a created agent in text chat mode with Vector + Neo4j Graph + Memory."""
    service = AgentChatService(session, settings)
    result = await service.run_turn(
        organization_id=current_user.organization_id,
        agent_id=payload.agent_id,
        message=payload.message,
        direction="sandbox_chat",
        call_session_id=payload.call_session_id,
        lead_id=payload.lead_id,
    )
    return SandboxChatOut(
        call_session_id=result.call_session_id,
        reply=result.reply,
        cards=[
            ChatCardOut(
                entity_key=c.entity_key,
                title=c.title,
                subtitle=c.subtitle,
                entity_type=c.entity_type,
                price=c.price,
                currency=c.currency,
                in_stock=c.in_stock,
                action_url=c.action_url,
                relations=c.relations,
            )
            for c in result.cards
        ],
        retrieval_mode=result.retrieval_mode,
        rag_ms=result.rag_ms,
        vector_ms=result.vector_ms,
        graph_ms=result.graph_ms,
        vector_hits=result.vector_hits,
        graph_hits=result.graph_hits,
        memory_hydrated=result.memory_hydrated,
        llm_provider=result.llm_provider,
        llm_model=result.llm_model,
        latency_ms=result.latency_ms,
        tools_used=[
            ToolExecutionTraceOut(
                tool_name=t.tool_name,
                provider_type=t.provider_type,
                status=t.status,
                latency_ms=t.latency_ms,
            )
            for t in result.tools_used
        ],
    )


@router.post("/session", response_model=SandboxSessionOut, status_code=status.HTTP_201_CREATED)
async def create_sandbox_session(
    payload: SandboxSessionRequest,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> SandboxSessionOut:
    """Create a sandbox CallSession and issue a LiveKit WebRTC test token."""
    service = SandboxService(session, settings)
    return await service.create_session(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        payload=payload,
    )
