from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models.agent import Agent, AgentVersion
from app.repositories.base import paginate_select


class AgentRepository:
    """Tenant-scoped data access for voice agents and immutable versions."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_agents(
        self,
        organization_id: uuid.UUID,
        *,
        status: str | None = None,
        search: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[Agent], int, int]:
        stmt = (
            select(Agent)
            .where(
                Agent.organization_id == organization_id,
                Agent.deleted_at.is_(None),
            )
            .order_by(Agent.updated_at.desc())
        )
        if status:
            stmt = stmt.where(Agent.status == status)
        if search:
            pattern = f"%{search.strip()}%"
            stmt = stmt.where(Agent.name.ilike(pattern))
        return await paginate_select(self._session, stmt, page=page, page_size=page_size)

    async def get_agent(
        self,
        organization_id: uuid.UUID,
        agent_id: uuid.UUID,
        *,
        with_active_version: bool = True,
    ) -> Agent | None:
        stmt = select(Agent).where(
            Agent.id == agent_id,
            Agent.organization_id == organization_id,
            Agent.deleted_at.is_(None),
        )
        if with_active_version:
            stmt = stmt.options(selectinload(Agent.active_version))
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def get_agent_by_slug(
        self, organization_id: uuid.UUID, slug: str
    ) -> Agent | None:
        stmt = select(Agent).where(
            Agent.organization_id == organization_id,
            Agent.slug == slug,
            Agent.deleted_at.is_(None),
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def get_next_version_number(self, agent_id: uuid.UUID) -> int:
        stmt = select(func.coalesce(func.max(AgentVersion.version_number), 0)).where(
            AgentVersion.agent_id == agent_id
        )
        current_max = int((await self._session.execute(stmt)).scalar_one())
        return current_max + 1

    async def list_versions(
        self, organization_id: uuid.UUID, agent_id: uuid.UUID
    ) -> list[AgentVersion]:
        stmt = (
            select(AgentVersion)
            .where(
                AgentVersion.agent_id == agent_id,
                AgentVersion.organization_id == organization_id,
            )
            .order_by(AgentVersion.version_number.desc())
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def get_version(
        self, organization_id: uuid.UUID, agent_id: uuid.UUID, version_id: uuid.UUID
    ) -> AgentVersion | None:
        stmt = select(AgentVersion).where(
            AgentVersion.id == version_id,
            AgentVersion.agent_id == agent_id,
            AgentVersion.organization_id == organization_id,
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    def add_agent(self, agent: Agent) -> Agent:
        self._session.add(agent)
        return agent

    def add_version(self, version: AgentVersion) -> AgentVersion:
        self._session.add(version)
        return version
