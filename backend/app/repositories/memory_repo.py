from __future__ import annotations

import uuid
from datetime import date
from typing import Sequence

from sqlalchemy import and_, desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.memory import (
    LeadMemoryDeal,
    LeadMemoryEpisodic,
    LeadMemoryProfile,
    LeadMemorySemantic,
)


class MemoryRepository:
    """Tenant-scoped persistence for the 4-tier conversational memory subsystem."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    # -------------------------------------------------------------------------
    # Tier 1: Lead / Caller Profile Memory
    # -------------------------------------------------------------------------
    async def get_profile_fact(
        self,
        organization_id: uuid.UUID,
        key: str,
        *,
        lead_id: uuid.UUID | None = None,
        phone_e164: str | None = None,
    ) -> LeadMemoryProfile | None:
        conditions = [
            LeadMemoryProfile.organization_id == organization_id,
            LeadMemoryProfile.key == key,
        ]
        if lead_id:
            conditions.append(LeadMemoryProfile.lead_id == lead_id)
        elif phone_e164:
            conditions.append(LeadMemoryProfile.phone_e164 == phone_e164)
        else:
            return None

        stmt = select(LeadMemoryProfile).where(and_(*conditions))
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def list_profile_facts(
        self,
        organization_id: uuid.UUID,
        *,
        lead_id: uuid.UUID | None = None,
        phone_e164: str | None = None,
    ) -> Sequence[LeadMemoryProfile]:
        conditions = [LeadMemoryProfile.organization_id == organization_id]
        if lead_id and phone_e164:
            conditions.append(
                or_(
                    LeadMemoryProfile.lead_id == lead_id,
                    LeadMemoryProfile.phone_e164 == phone_e164,
                )
            )
        elif lead_id:
            conditions.append(LeadMemoryProfile.lead_id == lead_id)
        elif phone_e164:
            conditions.append(LeadMemoryProfile.phone_e164 == phone_e164)
        else:
            return []

        stmt = select(LeadMemoryProfile).where(and_(*conditions)).order_by(LeadMemoryProfile.key)
        return (await self._session.execute(stmt)).scalars().all()

    def add_profile_fact(self, profile: LeadMemoryProfile) -> LeadMemoryProfile:
        self._session.add(profile)
        return profile

    async def delete_profile_fact(
        self, organization_id: uuid.UUID, profile_id: uuid.UUID
    ) -> bool:
        stmt = select(LeadMemoryProfile).where(
            LeadMemoryProfile.organization_id == organization_id,
            LeadMemoryProfile.id == profile_id,
        )
        item = (await self._session.execute(stmt)).scalar_one_or_none()
        if not item:
            return False
        await self._session.delete(item)
        return True

    # -------------------------------------------------------------------------
    # Tier 2: Semantic Long-Term Knowledge
    # -------------------------------------------------------------------------
    def add_semantic_fact(self, fact: LeadMemorySemantic) -> LeadMemorySemantic:
        self._session.add(fact)
        return fact

    async def list_semantic_facts(
        self,
        organization_id: uuid.UUID,
        *,
        lead_id: uuid.UUID | None = None,
        phone_e164: str | None = None,
        category: str | None = None,
        is_active: bool = True,
    ) -> Sequence[LeadMemorySemantic]:
        conditions = [
            LeadMemorySemantic.organization_id == organization_id,
            LeadMemorySemantic.is_active == is_active,
        ]
        if lead_id and phone_e164:
            conditions.append(
                or_(
                    LeadMemorySemantic.lead_id == lead_id,
                    LeadMemorySemantic.phone_e164 == phone_e164,
                )
            )
        elif lead_id:
            conditions.append(LeadMemorySemantic.lead_id == lead_id)
        elif phone_e164:
            conditions.append(LeadMemorySemantic.phone_e164 == phone_e164)
        else:
            return []

        if category:
            conditions.append(LeadMemorySemantic.category == category)

        stmt = select(LeadMemorySemantic).where(and_(*conditions)).order_by(desc(LeadMemorySemantic.created_at))
        return (await self._session.execute(stmt)).scalars().all()

    async def delete_semantic_fact(
        self, organization_id: uuid.UUID, semantic_id: uuid.UUID
    ) -> bool:
        stmt = select(LeadMemorySemantic).where(
            LeadMemorySemantic.organization_id == organization_id,
            LeadMemorySemantic.id == semantic_id,
        )
        item = (await self._session.execute(stmt)).scalar_one_or_none()
        if not item:
            return False
        await self._session.delete(item)
        return True

    # -------------------------------------------------------------------------
    # Tier 3: Episodic Interaction Summaries
    # -------------------------------------------------------------------------
    def add_episodic_log(self, log: LeadMemoryEpisodic) -> LeadMemoryEpisodic:
        self._session.add(log)
        return log

    async def get_episodic_by_session(
        self, organization_id: uuid.UUID, call_session_id: uuid.UUID
    ) -> LeadMemoryEpisodic | None:
        stmt = select(LeadMemoryEpisodic).where(
            LeadMemoryEpisodic.organization_id == organization_id,
            LeadMemoryEpisodic.call_session_id == call_session_id,
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def list_episodic_logs(
        self,
        organization_id: uuid.UUID,
        *,
        lead_id: uuid.UUID | None = None,
        phone_e164: str | None = None,
        limit: int = 10,
    ) -> Sequence[LeadMemoryEpisodic]:
        conditions = [LeadMemoryEpisodic.organization_id == organization_id]
        if lead_id and phone_e164:
            conditions.append(
                or_(
                    LeadMemoryEpisodic.lead_id == lead_id,
                    LeadMemoryEpisodic.phone_e164 == phone_e164,
                )
            )
        elif lead_id:
            conditions.append(LeadMemoryEpisodic.lead_id == lead_id)
        elif phone_e164:
            conditions.append(LeadMemoryEpisodic.phone_e164 == phone_e164)
        else:
            return []

        stmt = (
            select(LeadMemoryEpisodic)
            .where(and_(*conditions))
            .order_by(desc(LeadMemoryEpisodic.episode_date), desc(LeadMemoryEpisodic.created_at))
            .limit(limit)
        )
        return (await self._session.execute(stmt)).scalars().all()

    # -------------------------------------------------------------------------
    # Tier 4: Commercial Deal Progress
    # -------------------------------------------------------------------------
    async def get_deal(
        self,
        organization_id: uuid.UUID,
        lead_id: uuid.UUID,
    ) -> LeadMemoryDeal | None:
        stmt = select(LeadMemoryDeal).where(
            LeadMemoryDeal.organization_id == organization_id,
            LeadMemoryDeal.lead_id == lead_id,
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    def add_deal(self, deal: LeadMemoryDeal) -> LeadMemoryDeal:
        self._session.add(deal)
        return deal
