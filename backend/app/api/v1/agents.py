from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_roles
from app.db.models.identity import User
from app.db.models.knowledge import FaqCacheEntry
from app.db.session import get_db_session
from app.schemas.agent import (
    AgentCreate,
    AgentDefaultsOut,
    AgentDetailOut,
    AgentOut,
    AgentStatus,
    AgentUpdate,
    AgentVersionOut,
    AgentWidgetOut,
    AgentWidgetUpdate,
)
from app.schemas.common import MessageResponse, PaginatedResponse, PaginationMeta
from app.services.agent_service import AgentService

router = APIRouter(prefix="/agents", tags=["Voice Agents"])


@router.get("", response_model=PaginatedResponse[AgentOut])
async def list_agents(
    status_filter: AgentStatus | None = Query(default=None, alias="status"),
    search: str | None = Query(default=None, max_length=120),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[AgentOut]:
    """List voice agents belonging to the authenticated organization."""
    service = AgentService(session)
    items, total, total_pages = await service.list_agents(
        current_user.organization_id,
        status=status_filter,
        search=search,
        page=page,
        page_size=page_size,
    )
    return PaginatedResponse(
        items=[AgentOut.model_validate(item) for item in items],
        meta=PaginationMeta(page=page, page_size=page_size, total=total, total_pages=total_pages),
    )


@router.post("", response_model=AgentDetailOut, status_code=status.HTTP_201_CREATED)
async def create_agent(
    payload: AgentCreate,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
) -> AgentDetailOut:
    """Create a database-driven voice agent with its initial immutable version."""
    service = AgentService(session)
    agent = await service.create_agent(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        payload=payload,
    )
    return AgentDetailOut.model_validate(agent)


@router.get("/defaults", response_model=AgentDefaultsOut)
async def get_agent_defaults(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> AgentDefaultsOut:
    """Return canonical default agent models, timeouts, workflow stages, and guardrails."""
    from app.repositories.call_repo import CallRepository

    return AgentDefaultsOut(
        timezone=await CallRepository(session).get_timezone(current_user.organization_id)
    )


@router.get("/{agent_id}", response_model=AgentDetailOut)
async def get_agent(
    agent_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> AgentDetailOut:
    """Retrieve a voice agent and its active configuration version."""
    service = AgentService(session)
    agent = await service.get_agent(current_user.organization_id, agent_id)
    return AgentDetailOut.model_validate(agent)


@router.patch("/{agent_id}", response_model=AgentDetailOut)
async def update_agent(
    agent_id: uuid.UUID,
    payload: AgentUpdate,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
) -> AgentDetailOut:
    """Update agent metadata or create and activate a new configuration version."""
    service = AgentService(session)
    agent = await service.update_agent(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        agent_id=agent_id,
        payload=payload,
    )
    return AgentDetailOut.model_validate(agent)


@router.delete("/{agent_id}", response_model=MessageResponse)
async def delete_agent(
    agent_id: uuid.UUID,
    current_user: User = Depends(require_roles("owner", "admin")),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    """Soft-delete and archive a voice agent."""
    service = AgentService(session)
    await service.delete_agent(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        agent_id=agent_id,
    )
    return MessageResponse(message="Voice agent deleted")


@router.get("/{agent_id}/versions", response_model=list[AgentVersionOut])
async def list_agent_versions(
    agent_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[AgentVersionOut]:
    """List immutable configuration snapshots for an agent."""
    service = AgentService(session)
    versions = await service.list_versions(current_user.organization_id, agent_id)
    return [AgentVersionOut.model_validate(ver) for ver in versions]


@router.post("/{agent_id}/publish/{version_id}", response_model=AgentDetailOut)
async def publish_agent_version(
    agent_id: uuid.UUID,
    version_id: uuid.UUID,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
) -> AgentDetailOut:
    """Promote an existing version snapshot to be the agent's active version."""
    service = AgentService(session)
    agent = await service.publish_version(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        agent_id=agent_id,
        version_id=version_id,
    )
    return AgentDetailOut.model_validate(agent)


@router.delete("/{agent_id}/versions/{version_id}", response_model=MessageResponse)
async def delete_agent_version(
    agent_id: uuid.UUID,
    version_id: uuid.UUID,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    """Delete an inactive agent configuration version."""
    service = AgentService(session)
    version = await service.delete_version(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        agent_id=agent_id,
        version_id=version_id,
    )
    return MessageResponse(message=f"Version v{version.version_number} deleted successfully")


@router.get("/{agent_id}/widget", response_model=AgentWidgetOut)
async def get_agent_widget(
    agent_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> AgentWidgetOut:
    """Get website embed widget configuration and public widget key."""
    service = AgentService(session)
    return await service.get_widget_settings(current_user.organization_id, agent_id)


@router.put("/{agent_id}/widget", response_model=AgentWidgetOut)
async def update_agent_widget(
    agent_id: uuid.UUID,
    payload: AgentWidgetUpdate,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
) -> AgentWidgetOut:
    """Enable/disable website embed widget and save branding/domain allowlist."""
    service = AgentService(session)
    return await service.update_widget_settings(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        agent_id=agent_id,
        payload=payload,
    )


@router.post("/{agent_id}/widget/rotate-key", response_model=AgentWidgetOut)
async def rotate_agent_widget_key(
    agent_id: uuid.UUID,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
) -> AgentWidgetOut:
    """Generate a fresh public widget token, invalidating the old embed snippet."""
    service = AgentService(session)
    return await service.rotate_widget_key(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        agent_id=agent_id,
    )


@router.get("/{agent_id}/faq-cache", response_model=list[dict[str, object]])
async def list_agent_faq_cache(
    agent_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[dict[str, object]]:
    """List active-version semantic FAQ cache entries for this agent."""
    agent = await AgentService(session).get_agent(current_user.organization_id, agent_id)
    if not agent.active_version_id:
        return []
    rows = (
        (
            await session.execute(
                select(FaqCacheEntry)
                .where(
                    FaqCacheEntry.organization_id == current_user.organization_id,
                    FaqCacheEntry.agent_version_id == agent.active_version_id,
                )
                .order_by(FaqCacheEntry.hit_count.desc(), FaqCacheEntry.updated_at.desc())
                .limit(100)
            )
        )
        .scalars()
        .all()
    )
    return [
        {
            "id": str(r.id),
            "agent_version_id": str(r.agent_version_id),
            "canonical_question": r.canonical_question,
            "answer_text": r.answer_text,
            "hit_count": r.hit_count,
            "last_hit_at": r.last_hit_at.isoformat() if r.last_hit_at else None,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


@router.delete("/{agent_id}/faq-cache", response_model=MessageResponse)
async def clear_agent_faq_cache(
    agent_id: uuid.UUID,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    """Purge semantic FAQ cache entries for an agent's active version."""
    agent = await AgentService(session).get_agent(current_user.organization_id, agent_id)
    if not agent.active_version_id:
        return MessageResponse(message="No active version FAQ entries to clear")
    res = await session.execute(
        delete(FaqCacheEntry).where(
            FaqCacheEntry.organization_id == current_user.organization_id,
            FaqCacheEntry.agent_version_id == agent.active_version_id,
        )
    )
    await session.commit()
    return MessageResponse(message=f"Cleared {res.rowcount or 0} semantic FAQ cache entries")
