from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.analytics_repo import AnalyticsRepository
from app.schemas.analytics import (
    AgentAnalyticsItem,
    AnalyticsAgentsOut,
    AnalyticsCampaignsOut,
    AnalyticsOverviewOut,
    AnalyticsProvidersOut,
    AnalyticsQAOut,
    CampaignAnalyticsItem,
    OutcomeCountItem,
    ProviderAnalyticsItem,
)


class AnalyticsService:
    """Tenant-scoped operational, latency, and separated actual/estimated cost analytics."""

    def __init__(self, session: AsyncSession) -> None:
        self._repo = AnalyticsRepository(session)

    async def get_overview(self, organization_id: uuid.UUID) -> AnalyticsOverviewOut:
        data = await self._repo.get_call_overview(organization_id)
        outcomes = [
            OutcomeCountItem(outcome_type=o_type, count=cnt)
            for o_type, cnt in data.pop("outcomes", [])
        ]
        return AnalyticsOverviewOut(**data, outcomes=outcomes)

    async def get_campaigns(self, organization_id: uuid.UUID) -> AnalyticsCampaignsOut:
        rows = await self._repo.get_campaign_analytics(organization_id)
        return AnalyticsCampaignsOut(items=[CampaignAnalyticsItem(**row) for row in rows])

    async def get_agents(self, organization_id: uuid.UUID) -> AnalyticsAgentsOut:
        rows = await self._repo.get_agent_analytics(organization_id)
        return AnalyticsAgentsOut(items=[AgentAnalyticsItem(**row) for row in rows])

    async def get_providers(self, organization_id: uuid.UUID) -> AnalyticsProvidersOut:
        rows = await self._repo.get_provider_analytics(organization_id)
        return AnalyticsProvidersOut(items=[ProviderAnalyticsItem(**row) for row in rows])

    async def get_qa_scorecards(self, organization_id: uuid.UUID) -> AnalyticsQAOut:
        data = await self._repo.get_qa_scorecards(organization_id)
        return AnalyticsQAOut(**data)
