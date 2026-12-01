from __future__ import annotations

import uuid

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.provider import ProviderConfiguration, TelephonyTrunk
from app.repositories.base import paginate_select


class ProviderRepository:
    """Tenant-scoped data access for AI/MCP provider configs and telephony trunks."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_providers(
        self,
        organization_id: uuid.UUID,
        *,
        category: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[ProviderConfiguration], int, int]:
        stmt = (
            select(ProviderConfiguration)
            .where(ProviderConfiguration.organization_id == organization_id)
            .order_by(ProviderConfiguration.created_at.desc())
        )
        if category:
            stmt = stmt.where(ProviderConfiguration.category == category)
        return await paginate_select(self._session, stmt, page=page, page_size=page_size)

    async def get_provider(
        self, organization_id: uuid.UUID, provider_id: uuid.UUID
    ) -> ProviderConfiguration | None:
        stmt = select(ProviderConfiguration).where(
            ProviderConfiguration.id == provider_id,
            ProviderConfiguration.organization_id == organization_id,
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def clear_default_for_category(self, organization_id: uuid.UUID, category: str) -> None:
        stmt = (
            update(ProviderConfiguration)
            .where(
                ProviderConfiguration.organization_id == organization_id,
                ProviderConfiguration.category == category,
                ProviderConfiguration.is_default.is_(True),
            )
            .values(is_default=False)
        )
        await self._session.execute(stmt)

    def add_provider(self, provider: ProviderConfiguration) -> ProviderConfiguration:
        self._session.add(provider)
        return provider

    async def delete_provider(self, provider: ProviderConfiguration) -> None:
        await self._session.delete(provider)

    async def list_trunks(
        self,
        organization_id: uuid.UUID,
        *,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[TelephonyTrunk], int, int]:
        stmt = (
            select(TelephonyTrunk)
            .where(TelephonyTrunk.organization_id == organization_id)
            .order_by(TelephonyTrunk.created_at.desc())
        )
        return await paginate_select(self._session, stmt, page=page, page_size=page_size)

    async def get_trunk(
        self, organization_id: uuid.UUID, trunk_id: uuid.UUID
    ) -> TelephonyTrunk | None:
        stmt = select(TelephonyTrunk).where(
            TelephonyTrunk.id == trunk_id,
            TelephonyTrunk.organization_id == organization_id,
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    def add_trunk(self, trunk: TelephonyTrunk) -> TelephonyTrunk:
        self._session.add(trunk)
        return trunk

    async def delete_trunk(self, trunk: TelephonyTrunk) -> None:
        await self._session.delete(trunk)

    async def get_default_outbound_trunk(self, organization_id: uuid.UUID) -> TelephonyTrunk | None:
        stmt = (
            select(TelephonyTrunk)
            .where(
                TelephonyTrunk.organization_id == organization_id,
                TelephonyTrunk.is_active.is_(True),
                TelephonyTrunk.direction.in_(["outbound", "both"]),
            )
            .order_by(TelephonyTrunk.created_at.desc())
            .limit(1)
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def find_trunk_for_inbound_webhook(
        self,
        *,
        livekit_trunk_id: str | None = None,
        called_number: str | None = None,
        trunk_id: uuid.UUID | None = None,
    ) -> TelephonyTrunk | None:
        from sqlalchemy import or_

        from app.core.exceptions import ValidationDomainError
        from app.db.models.identity import Organization

        stmt = (
            select(TelephonyTrunk)
            .join(Organization)
            .where(
                Organization.is_active.is_(True),
                TelephonyTrunk.is_active.is_(True),
                TelephonyTrunk.direction.in_(["inbound", "both"]),
            )
        )
        if trunk_id:
            stmt = stmt.where(TelephonyTrunk.id == trunk_id)
        elif livekit_trunk_id:
            stmt = stmt.where(
                or_(
                    TelephonyTrunk.livekit_trunk_id == livekit_trunk_id,
                    TelephonyTrunk.config_json["livekit_inbound_trunk_id"].as_string()
                    == livekit_trunk_id,
                )
            )
        elif called_number:
            stmt = stmt.where(TelephonyTrunk.caller_id == called_number)
        else:
            return None
        matches = list((await self._session.scalars(stmt.limit(2))).all())
        if len(matches) > 1:
            raise ValidationDomainError("Inbound SIP identifiers match multiple trunks")
        return matches[0] if matches else None
