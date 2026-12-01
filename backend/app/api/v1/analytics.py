from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.db.models.identity import User
from app.db.session import get_db_session
from app.schemas.analytics import (
    AnalyticsAgentsOut,
    AnalyticsCampaignsOut,
    AnalyticsOverviewOut,
    AnalyticsProvidersOut,
    AnalyticsQAOut,
)
from app.services.analytics_service import AnalyticsService

router = APIRouter(prefix="/analytics", tags=["Analytics"])


@router.get("/overview", response_model=AnalyticsOverviewOut)
async def analytics_overview(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> AnalyticsOverviewOut:
    """Return measured call, latency, and separated actual/estimated cost KPIs."""
    return await AnalyticsService(session).get_overview(current_user.organization_id)


@router.get("/campaigns", response_model=AnalyticsCampaignsOut)
async def analytics_campaigns(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> AnalyticsCampaignsOut:
    """Return per-campaign lead funnel and measured telemetry breakdown."""
    return await AnalyticsService(session).get_campaigns(current_user.organization_id)


@router.get("/agents", response_model=AnalyticsAgentsOut)
async def analytics_agents(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> AnalyticsAgentsOut:
    """Return per-agent qualification rate, latency, and cost breakdown."""
    return await AnalyticsService(session).get_agents(current_user.organization_id)


@router.get("/providers", response_model=AnalyticsProvidersOut)
async def analytics_providers(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> AnalyticsProvidersOut:
    """Return measured unit consumption grouped by STT, LLM, TTS, and SIP providers."""
    return await AnalyticsService(session).get_providers(current_user.organization_id)


@router.get("/qa", response_model=AnalyticsQAOut)
async def analytics_qa(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> AnalyticsQAOut:
    """Return automated LLM-as-a-Judge QA scorecards across prompt versions & calls."""
    return await AnalyticsService(session).get_qa_scorecards(current_user.organization_id)
