from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.crm import CallbackSchedule, ConsentRecord, Lead, SuppressionEntry
from app.repositories.base import paginate_select


class LeadRepository:
    """Tenant-scoped persistence for leads, consent records, and suppression/DND list."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add_lead(self, lead: Lead) -> Lead:
        self._session.add(lead)
        return lead

    async def get_lead(
        self,
        organization_id: uuid.UUID,
        lead_id: uuid.UUID,
        *,
        include_deleted: bool = False,
    ) -> Lead | None:
        stmt = select(Lead).where(
            Lead.id == lead_id,
            Lead.organization_id == organization_id,
        )
        if not include_deleted:
            stmt = stmt.where(Lead.deleted_at.is_(None))
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def get_lead_by_phone(self, organization_id: uuid.UUID, phone_e164: str) -> Lead | None:
        stmt = select(Lead).where(
            Lead.organization_id == organization_id,
            Lead.phone_e164 == phone_e164,
            Lead.deleted_at.is_(None),
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def list_leads(
        self,
        organization_id: uuid.UUID,
        *,
        status: str | None = None,
        agent_id: uuid.UUID | None = None,
        search: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[Lead], int, int]:
        stmt = (
            select(Lead)
            .where(
                Lead.organization_id == organization_id,
                Lead.deleted_at.is_(None),
            )
            .order_by(Lead.created_at.desc())
        )
        if status:
            stmt = stmt.where(Lead.status == status)
        if agent_id:
            stmt = stmt.where(Lead.assigned_agent_id == agent_id)
        if search:
            pattern = f"%{search.strip()}%"
            stmt = stmt.where(
                or_(
                    Lead.full_name.ilike(pattern),
                    Lead.phone_e164.ilike(pattern),
                    Lead.company.ilike(pattern),
                    Lead.email.ilike(pattern),
                )
            )
        return await paginate_select(self._session, stmt, page=page, page_size=page_size)

    def add_consent(self, consent: ConsentRecord) -> ConsentRecord:
        self._session.add(consent)
        return consent

    async def list_consents_for_phone(
        self, organization_id: uuid.UUID, phone_e164: str
    ) -> list[ConsentRecord]:
        stmt = (
            select(ConsentRecord)
            .where(
                ConsentRecord.organization_id == organization_id,
                ConsentRecord.phone_e164 == phone_e164,
            )
            .order_by(ConsentRecord.recorded_at.desc())
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def has_valid_consent(
        self,
        organization_id: uuid.UUID,
        phone_e164: str,
        *,
        channel: str = "voice",
    ) -> bool:
        now = datetime.now(UTC)
        stmt = (
            select(ConsentRecord)
            .where(
                ConsentRecord.organization_id == organization_id,
                ConsentRecord.phone_e164 == phone_e164,
                ConsentRecord.channel == channel,
            )
            .order_by(ConsentRecord.recorded_at.desc())
            .limit(1)
        )
        latest = (await self._session.execute(stmt)).scalar_one_or_none()
        if not latest or not latest.granted:
            return False
        if latest.expires_at is not None:
            exp = (
                latest.expires_at.replace(tzinfo=UTC)
                if latest.expires_at.tzinfo is None
                else latest.expires_at
            )
            if exp <= now:
                return False
        return True

    async def get_suppression(
        self, organization_id: uuid.UUID, phone_e164: str
    ) -> SuppressionEntry | None:
        import hashlib

        from app.core.config import get_settings
        from app.core.security import suppression_digest

        digest = suppression_digest(
            phone_e164, organization_id, get_settings().suppression_hash_key
        )
        legacy = "sha256:" + hashlib.sha256(phone_e164.encode()).hexdigest()[:24]
        stmt = (
            select(SuppressionEntry)
            .where(
                SuppressionEntry.organization_id == organization_id,
                SuppressionEntry.phone_e164.in_([phone_e164, digest, legacy]),
            )
            .order_by(SuppressionEntry.suppressed_at.desc())
            .limit(1)
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def get_suppression_by_id(
        self, organization_id: uuid.UUID, suppression_id: uuid.UUID
    ) -> SuppressionEntry | None:
        stmt = select(SuppressionEntry).where(
            SuppressionEntry.id == suppression_id,
            SuppressionEntry.organization_id == organization_id,
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def list_suppressions(
        self,
        organization_id: uuid.UUID,
        *,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[SuppressionEntry], int, int]:
        stmt = (
            select(SuppressionEntry)
            .where(SuppressionEntry.organization_id == organization_id)
            .order_by(SuppressionEntry.suppressed_at.desc())
        )
        return await paginate_select(self._session, stmt, page=page, page_size=page_size)

    async def upsert_suppression(
        self,
        *,
        organization_id: uuid.UUID,
        phone_e164: str,
        reason: str,
        source_call_id: uuid.UUID | None = None,
    ) -> SuppressionEntry:
        existing = await self.get_suppression(organization_id, phone_e164)
        if existing:
            existing.reason = reason
            if source_call_id is not None:
                existing.source_call_id = source_call_id
            existing.suppressed_at = datetime.now(UTC)
            return existing
        entry = SuppressionEntry(
            organization_id=organization_id,
            phone_e164=phone_e164,
            reason=reason,
            source_call_id=source_call_id,
        )
        self._session.add(entry)
        return entry

    async def delete_suppression(self, entry: SuppressionEntry) -> None:
        await self._session.delete(entry)

    async def list_existing_phones(self, organization_id: uuid.UUID, phones: list[str]) -> set[str]:
        if not phones:
            return set()
        stmt = select(Lead.phone_e164).where(
            Lead.organization_id == organization_id,
            Lead.deleted_at.is_(None),
            Lead.phone_e164.in_(phones),
        )
        return set((await self._session.execute(stmt)).scalars().all())

    async def list_leads_by_ids(
        self, organization_id: uuid.UUID, lead_ids: list[uuid.UUID]
    ) -> list[Lead]:
        if not lead_ids:
            return []
        stmt = select(Lead).where(
            Lead.organization_id == organization_id,
            Lead.deleted_at.is_(None),
            Lead.id.in_(lead_ids),
        )
        return list((await self._session.execute(stmt)).scalars().all())

    def add_callback(self, callback: CallbackSchedule) -> CallbackSchedule:
        self._session.add(callback)
        return callback

    async def get_callback(
        self, organization_id: uuid.UUID, callback_id: uuid.UUID
    ) -> CallbackSchedule | None:
        stmt = select(CallbackSchedule).where(
            CallbackSchedule.id == callback_id,
            CallbackSchedule.organization_id == organization_id,
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def list_callbacks(
        self,
        organization_id: uuid.UUID,
        *,
        status: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[CallbackSchedule], int, int]:
        stmt = (
            select(CallbackSchedule)
            .where(CallbackSchedule.organization_id == organization_id)
            .order_by(CallbackSchedule.scheduled_for.asc())
        )
        if status:
            stmt = stmt.where(CallbackSchedule.status == status)
        return await paginate_select(self._session, stmt, page=page, page_size=page_size)
