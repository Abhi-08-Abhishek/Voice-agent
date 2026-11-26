from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from arq.connections import RedisSettings
from arq.cron import cron
from sqlalchemy import select

from app.core.config import get_settings
from app.db.models.call import CallSession
from app.db.session import AsyncSessionFactory
from app.services.campaign_service import CampaignService
from app.services.compliance_service import ComplianceService
from app.services.knowledge_service import KnowledgeService

logger = structlog.get_logger(__name__)


async def ingest_knowledge_document(
    _ctx: dict[str, Any],
    organization_id: str,
    knowledge_source_id: str,
    document_id: str,
) -> dict[str, Any]:
    """ARQ background task that extracts, chunks, embeds, and indexes an uploaded document."""
    settings = get_settings()
    async with AsyncSessionFactory() as session:
        service = KnowledgeService(session, settings)
        result = await service.execute_stored_document_ingestion(
            uuid.UUID(organization_id),
            uuid.UUID(knowledge_source_id),
            uuid.UUID(document_id),
        )
        logger.info("arq.knowledge_ingested", **result)
        return result


async def reap_stale_calls(_ctx: dict[str, Any]) -> int:
    """Periodic reaper closing orphaned active calls & scheduling campaign retries."""
    now = datetime.now(UTC)
    cutoff = now - timedelta(hours=2)
    async with AsyncSessionFactory() as session:
        stmt = select(CallSession).where(
            CallSession.status.in_(["initiated", "ringing", "in_progress"]),
            CallSession.started_at < cutoff,
        )
        stale_calls = list((await session.execute(stmt)).scalars().all())
        for call in stale_calls:
            call.status = "failed"
            call.termination_reason = "stale_session_reaped"
            call.ended_at = now
            await CampaignService.reconcile_call_to_campaign(
                session, call, is_voicemail_amd=False, now_utc=now
            )
        await session.commit()
        count = len(stale_calls)
        if count:
            logger.warning("arq.stale_calls_reaped", count=count)
        return count


async def dispatch_campaign_task(
    _ctx: dict[str, Any],
    organization_id: str,
    campaign_id: str,
) -> dict[str, Any]:
    """ARQ background task executing one compliance-gated dialing tick for a campaign."""
    settings = get_settings()
    async with AsyncSessionFactory() as session:
        service = CampaignService(session, settings)
        result = await service.dispatch_campaign_batch(
            organization_id=uuid.UUID(organization_id),
            campaign_id=uuid.UUID(campaign_id),
        )
        return result.model_dump(mode="json")


async def poll_running_campaigns(_ctx: dict[str, Any]) -> list[dict[str, Any]]:
    """Periodic ARQ cron ticking all active running campaigns across tenants."""
    settings = get_settings()
    async with AsyncSessionFactory() as session:
        service = CampaignService(session, settings)
        summaries = await service.run_all_running_campaigns_tick()
        if summaries:
            logger.info("arq.campaigns_polled", campaigns=len(summaries))
        return summaries


async def dpdp_retention_sweep(_ctx: dict[str, Any]) -> dict[str, Any]:
    """Scheduled daily DPDP retention sweep purging expired recordings and transcripts."""
    settings = get_settings()
    async with AsyncSessionFactory() as session:
        service = ComplianceService(session)
        res = await service.run_dpdp_retention_sweep(settings=settings)
        logger.info("arq.dpdp_retention_sweep", **res.model_dump(mode="json"))
        return res.model_dump(mode="json")


def _worker_redis_settings() -> RedisSettings:
    settings = get_settings()
    return RedisSettings.from_dsn(settings.redis_url)


class WorkerSettings:
    """ARQ worker entrypoint: `uv run arq app.workers.arq_worker.WorkerSettings`."""

    functions = [
        ingest_knowledge_document,
        reap_stale_calls,
        dispatch_campaign_task,
        poll_running_campaigns,
        dpdp_retention_sweep,
    ]
    cron_jobs = [
        cron(reap_stale_calls, minute={0, 15, 30, 45}),
        cron(poll_running_campaigns, minute=set(range(60))),
        cron(dpdp_retention_sweep, hour=2, minute=30),
    ]
    redis_settings = _worker_redis_settings()
    max_jobs = 10
    job_timeout = 300
