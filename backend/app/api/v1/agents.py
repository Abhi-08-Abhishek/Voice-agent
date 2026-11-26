from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_roles
from app.db.models.identity import User
from app.db.session import get_db_session
from app.schemas.agent import (
    AgentCreate,
    AgentDetailOut,
    AgentOut,
    AgentStatus,
    AgentUpdate,
    AgentVersionOut,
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
        meta=PaginationMeta(
            page=page, page_size=page_size, total=total, total_pages=total_pages
        ),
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

