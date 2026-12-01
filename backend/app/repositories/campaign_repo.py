from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.call import CallJob, CallSession
from app.db.models.crm import Campaign, CampaignLead, Lead
from app.repositories.base import paginate_select
from app.repositories.call_repo import CallRepository


class CampaignRepository:
    """Tenant-scoped persistence for outbound campaigns, enrolled leads, and call jobs."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add_campaign(self, campaign: Campaign) -> Campaign:
        self._session.add(campaign)
        return campaign

    async def get_campaign(
        self, organization_id: uuid.UUID, campaign_id: uuid.UUID
    ) -> Campaign | None:
        stmt = select(Campaign).where(
            Campaign.id == campaign_id,
            Campaign.organization_id == organization_id,
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def list_campaigns(
        self,
        organization_id: uuid.UUID,
        *,
        status: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[Campaign], int, int]:
        stmt = (
            select(Campaign)
            .where(Campaign.organization_id == organization_id)
            .order_by(Campaign.created_at.desc())
        )
        if status:
            stmt = stmt.where(Campaign.status == status)
        return await paginate_select(self._session, stmt, page=page, page_size=page_size)

    async def list_running_campaigns(self) -> list[Campaign]:
        stmt = (
            select(Campaign).where(Campaign.status == "running").order_by(Campaign.updated_at.asc())
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def get_campaign_state_counts(
        self, organization_id: uuid.UUID, campaign_id: uuid.UUID
    ) -> dict[str, int]:
        stmt = (
            select(CampaignLead.state, func.count(CampaignLead.id))
            .where(
                CampaignLead.organization_id == organization_id,
                CampaignLead.campaign_id == campaign_id,
            )
            .group_by(CampaignLead.state)
        )
        rows = (await self._session.execute(stmt)).all()
        counts = {str(state): int(cnt) for state, cnt in rows}
        counts["total_leads"] = sum(counts.values())
        return counts

    async def list_existing_enrolled_lead_ids(
        self, organization_id: uuid.UUID, campaign_id: uuid.UUID, lead_ids: list[uuid.UUID]
    ) -> set[uuid.UUID]:
        if not lead_ids:
            return set()
        stmt = select(CampaignLead.lead_id).where(
            CampaignLead.organization_id == organization_id,
            CampaignLead.campaign_id == campaign_id,
            CampaignLead.lead_id.in_(lead_ids),
        )
        return set((await self._session.execute(stmt)).scalars().all())

    def add_campaign_lead(self, entry: CampaignLead) -> CampaignLead:
        self._session.add(entry)
        return entry

    async def list_campaign_leads(
        self,
        organization_id: uuid.UUID,
        campaign_id: uuid.UUID,
        *,
        state: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[tuple[CampaignLead, Lead, str | None]], int, int]:
        stmt = (
            select(CampaignLead, Lead, CallSession.status)
            .join(Lead, Lead.id == CampaignLead.lead_id)
            .outerjoin(CallSession, CallSession.id == CampaignLead.last_call_id)
            .where(
                CampaignLead.organization_id == organization_id,
                CampaignLead.campaign_id == campaign_id,
                Lead.deleted_at.is_(None),
            )
            .order_by(CampaignLead.updated_at.desc())
        )
        if state:
            stmt = stmt.where(CampaignLead.state == state)

        count_stmt = select(func.count()).select_from(stmt.order_by(None).subquery())
        total = int((await self._session.execute(count_stmt)).scalar_one())
        total_pages = max((total + page_size - 1) // page_size, 1)
        offset = (page - 1) * page_size
        rows = (await self._session.execute(stmt.offset(offset).limit(page_size))).all()
        return [(row[0], row[1], row[2]) for row in rows], total, total_pages

    async def list_due_campaign_leads(
        self,
        organization_id: uuid.UUID,
        campaign_id: uuid.UUID,
        *,
        now: datetime,
        limit: int,
    ) -> list[tuple[CampaignLead, Lead]]:
        stmt = (
            select(CampaignLead, Lead)
            .join(Lead, Lead.id == CampaignLead.lead_id)
            .where(
                CampaignLead.organization_id == organization_id,
                CampaignLead.campaign_id == campaign_id,
                CampaignLead.state.in_(["pending", "retry_scheduled"]),
                or_(
                    CampaignLead.next_attempt_at.is_(None),
                    CampaignLead.next_attempt_at <= now,
                ),
                Lead.deleted_at.is_(None),
            )
            .order_by(CampaignLead.attempt_count.asc(), CampaignLead.created_at.asc())
            .limit(limit)
            .with_for_update(skip_locked=True, of=CampaignLead)
        )
        rows = (await self._session.execute(stmt)).all()
        return [(row[0], row[1]) for row in rows]

    async def count_open_campaign_leads(
        self, organization_id: uuid.UUID, campaign_id: uuid.UUID
    ) -> int:
        stmt = select(func.count(CampaignLead.id)).where(
            CampaignLead.organization_id == organization_id,
            CampaignLead.campaign_id == campaign_id,
            CampaignLead.state.in_(["pending", "retry_scheduled", "dialing"]),
        )
        return int((await self._session.execute(stmt)).scalar_one())

    async def count_active_calls_for_campaign(
        self, organization_id: uuid.UUID, campaign_id: uuid.UUID
    ) -> int:
        stmt = select(func.count(CallSession.id)).where(
            CallSession.organization_id == organization_id,
            CallSession.campaign_id == campaign_id,
            CallSession.status.in_(CallRepository.ACTIVE_STATUSES),
        )
        return int((await self._session.execute(stmt)).scalar_one())

    async def count_recent_dispatches_for_trunk(
        self, organization_id: uuid.UUID, trunk_id: uuid.UUID, *, window_seconds: int = 1
    ) -> int:
        since = datetime.now(UTC) - timedelta(seconds=window_seconds)
        stmt = select(func.count(CallSession.id)).where(
            CallSession.organization_id == organization_id,
            CallSession.telephony_trunk_id == trunk_id,
            CallSession.direction == "outbound",
            CallSession.started_at >= since,
        )
        return int((await self._session.execute(stmt)).scalar_one())

    async def get_call_job_by_idempotency_key(self, idempotency_key: str) -> CallJob | None:
        stmt = select(CallJob).where(CallJob.idempotency_key == idempotency_key)
        return (await self._session.execute(stmt)).scalar_one_or_none()

    def add_call_job(self, job: CallJob) -> CallJob:
        self._session.add(job)
        return job

    async def get_campaign_lead_for_call(
        self, organization_id: uuid.UUID, campaign_id: uuid.UUID, call_session_id: uuid.UUID
    ) -> CampaignLead | None:
        stmt = select(CampaignLead).where(
            CampaignLead.organization_id == organization_id,
            CampaignLead.campaign_id == campaign_id,
            CampaignLead.last_call_id == call_session_id,
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()
