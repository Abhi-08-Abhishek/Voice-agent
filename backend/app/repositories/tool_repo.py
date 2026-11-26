from __future__ import annotations

import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent import AgentToolPermission


class ToolPermissionRepository:
    """Tenant-scoped persistence for per-agent MCP/CRM tool permissions."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_agent_permissions(
        self, organization_id: uuid.UUID, agent_id: uuid.UUID
    ) -> list[AgentToolPermission]:
        stmt = (
            select(AgentToolPermission)
            .where(
                AgentToolPermission.organization_id == organization_id,
                AgentToolPermission.agent_id == agent_id,
            )
            .order_by(AgentToolPermission.tool_name.asc())
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def replace_agent_permissions(
        self,
        organization_id: uuid.UUID,
        agent_id: uuid.UUID,
        items: list[AgentToolPermission],
    ) -> None:
        await self._session.execute(
            delete(AgentToolPermission).where(
                AgentToolPermission.organization_id == organization_id,
                AgentToolPermission.agent_id == agent_id,
            )
        )
        if items:
            self._session.add_all(items)
