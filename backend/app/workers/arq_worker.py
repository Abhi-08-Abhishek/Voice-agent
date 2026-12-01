from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from arq.connections import RedisSettings
from arq.cron import cron
from sqlalchemy import exists, or_, select

from app.core.config import get_settings
from app.db.models.call import CallJob, CallOutcome, CallSession, ToolExecution, TranscriptSegment
from app.db.models.crm import CampaignLead, Lead
from app.db.session import AsyncSessionFactory
from app.services.campaign_service import CampaignService
from app.services.compliance_service import ComplianceService
from app.services.knowledge_service import KnowledgeService
from app.services.memory_consolidation import MemoryConsolidationWorker
from app.services.qa_service import CallQAService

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
        stmt = (
            select(CallSession)
            .limit(10)
            .where(
                CallSession.status.in_(["initiated", "ringing", "in_progress"]),
                or_(
                    CallSession.started_at < cutoff,
                    (CallSession.direction == "web_voice")
                    & CallSession.answered_at.is_(None)
                    & (
                        CallSession.started_at
                        < now - timedelta(minutes=get_settings().widget_session_minutes)
                    ),
                ),
            )
        )
        stale_calls = list((await session.scalars(stmt.with_for_update(skip_locked=True))).all())
        from livekit import api

        from app.services.telephony_service import LiveKitSDKGateway

        closed = 0
        for call in stale_calls:
            try:
                await asyncio.wait_for(
                    LiveKitSDKGateway(get_settings()).delete_room(call.livekit_room_name), 10
                )
            except api.TwirpError as exc:
                if exc.code != "not_found":
                    logger.warning("arq.stale_room_close_failed", call_id=str(call.id))
                    continue
            except Exception:
                logger.warning("arq.stale_room_close_failed", call_id=str(call.id))
                continue
            call.status = "failed"
            call.termination_reason = "stale_session_reaped"
            call.ended_at = now
            await CampaignService.reconcile_call_to_campaign(session, call, now_utc=now)
            closed += 1
        unstarted = list(
            (
                await session.scalars(
                    select(CallJob)
                    .where(
                        CallJob.status == "dispatching",
                        CallJob.scheduled_for < now - timedelta(minutes=5),
                        ~exists().where(CallSession.call_job_id == CallJob.id),
                    )
                    .limit(100)
                    .with_for_update(skip_locked=True)
                )
            ).all()
        )
        for job in unstarted:
            lead = await session.get(CampaignLead, job.campaign_lead_id, with_for_update=True)
            if (
                lead
                and lead.state == "dialing"
                and job.idempotency_key.endswith(f"att-{lead.attempt_count}")
            ):
                job.status = "deferred"
                lead.attempt_count -= 1
                lead.state = "retry_scheduled"
                lead.next_attempt_at = now
        await session.commit()
        count = closed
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


async def consolidate_session_memory(
    _ctx: dict[str, Any],
    organization_id: str,
    call_session_id: str,
) -> dict[str, Any]:
    """ARQ background task extracting 4-tier memories via LLM after chat or voice turns."""
    settings = get_settings()
    async with AsyncSessionFactory() as session:
        worker = MemoryConsolidationWorker(session, settings)
        res = await worker.consolidate_completed_call(
            uuid.UUID(organization_id),
            uuid.UUID(call_session_id),
        )
        await session.commit()
        return res


async def evaluate_call_qa(
    _ctx: dict[str, Any],
    organization_id: str,
    call_session_id: str,
) -> dict[str, Any]:
    """ARQ task grading a call session via structured LLM-as-a-Judge QA rubric."""
    settings = get_settings()
    async with AsyncSessionFactory() as session:
        service = CallQAService(session, settings)
        return await service.evaluate_call_session(
            uuid.UUID(organization_id),
            uuid.UUID(call_session_id),
            raise_on_empty=False,
        )


async def evaluate_pending_qa_calls(_ctx: dict[str, Any]) -> int:
    """Periodic ARQ cron evaluating completed calls that have transcripts and no QA scorecard."""
    settings = get_settings()
    async with AsyncSessionFactory() as session:
        evaluated_exists = exists().where(
            CallOutcome.call_session_id == CallSession.id,
            CallOutcome.qa_evaluated_at.is_not(None),
        )
        has_transcript = exists().where(TranscriptSegment.call_session_id == CallSession.id)
        stmt = (
            select(CallSession.id, CallSession.organization_id)
            .where(
                CallSession.status.in_(["completed", "transferred"]),
                or_(
                    CallSession.termination_reason.is_(None),
                    CallSession.termination_reason.not_in(["data_erased", "data_expired"]),
                ),
                has_transcript,
                ~evaluated_exists,
            )
            .order_by(CallSession.ended_at.desc())
            .limit(10)
        )
        rows = (await session.execute(stmt)).all()
        count = 0
        for cid, oid in rows:
            try:
                async with AsyncSessionFactory() as eval_session:
                    res = await CallQAService(eval_session, settings).evaluate_call_session(
                        oid, cid, raise_on_empty=False
                    )
                    if res.get("evaluated"):
                        count += 1
            except Exception as exc:
                logger.warning("arq.qa_eval_failed", call_session_id=str(cid), error=str(exc))
        if count:
            logger.info("arq.qa_calls_evaluated", count=count)
        return count


def _worker_redis_settings() -> RedisSettings:
    settings = get_settings()
    return RedisSettings.from_dsn(settings.redis_url)


async def consolidate_pending_memory(ctx: dict[str, Any]) -> int:
    async with AsyncSessionFactory() as session:
        marker = exists().where(
            ToolExecution.call_session_id == CallSession.id,
            ToolExecution.tool_name == "memory_consolidation",
            ToolExecution.status == "success",
        )
        rows = (
            await session.execute(
                select(CallSession.organization_id, CallSession.id)
                .join(
                    Lead,
                    Lead.id == CallSession.lead_id,
                )
                .where(
                    CallSession.status.in_(["completed", "transferred"]),
                    Lead.deleted_at.is_(None),
                    or_(
                        CallSession.termination_reason.is_(None),
                        CallSession.termination_reason.not_in(["data_erased", "data_expired"]),
                    ),
                    ~marker,
                    exists().where(TranscriptSegment.call_session_id == CallSession.id),
                )
                .order_by(CallSession.ended_at)
                .limit(10)
            )
        ).all()
        for organization_id, call_id in rows:
            await ctx["redis"].enqueue_job(
                "consolidate_session_memory",
                str(organization_id),
                str(call_id),
                _job_id=f"consolidate_session_memory:{call_id}",
            )
        return len(rows)


async def purge_recordings(_ctx: dict[str, Any]) -> int:
    from app.services.storage_service import purge_deleted_recordings

    async with AsyncSessionFactory() as session:
        return await purge_deleted_recordings(session, get_settings())


async def start_pending_recordings(_ctx: dict[str, Any]) -> int:
    from app.db.models.call import CallRecording
    from app.services.telephony_service import LiveKitSDKGateway

    async with AsyncSessionFactory() as session:
        rows = (
            await session.execute(
                select(CallRecording, CallSession.livekit_room_name)
                .join(CallSession, CallSession.id == CallRecording.call_session_id)
                .where(
                    CallRecording.egress_id.is_(None),
                    CallRecording.deleted_at.is_(None),
                    CallSession.status.in_(["ringing", "in_progress"]),
                )
                .limit(10)
                .with_for_update(of=CallRecording, skip_locked=True)
            )
        ).all()
        started = 0
        gateway = LiveKitSDKGateway(get_settings())
        for recording, room_name in rows:
            try:
                recording.egress_id = await asyncio.wait_for(
                    gateway.start_room_audio_egress(
                        room_name=room_name,
                        storage_bucket=recording.storage_bucket,
                        storage_key=recording.storage_key,
                    ),
                    10,
                )
                started += int(bool(recording.egress_id))
            except Exception as exc:
                logger.warning(
                    "arq.recording_start_pending",
                    recording_id=str(recording.id),
                    error_type=type(exc).__name__,
                )
        await session.commit()
        return started


async def worker_heartbeat(ctx: dict[str, Any]) -> None:
    await ctx["redis"].set("workers:arq:heartbeat", datetime.now(UTC).isoformat(), ex=45)


class WorkerSettings:
    """ARQ worker entrypoint: `uv run arq app.workers.arq_worker.WorkerSettings`."""

    on_startup = worker_heartbeat
    functions = [
        ingest_knowledge_document,
        reap_stale_calls,
        dispatch_campaign_task,
        poll_running_campaigns,
        dpdp_retention_sweep,
        consolidate_session_memory,
        evaluate_call_qa,
        evaluate_pending_qa_calls,
    ]
    cron_jobs = [
        cron(worker_heartbeat, second={0, 15, 30, 45}),
        cron(purge_recordings, minute=set(range(60))),
        cron(start_pending_recordings, second={0, 15, 30, 45}),
        cron(consolidate_pending_memory, minute=set(range(60))),
        cron(reap_stale_calls, minute={0, 15, 30, 45}),
        cron(poll_running_campaigns, minute=set(range(60))),
        cron(evaluate_pending_qa_calls, minute=set(range(60))),
        cron(dpdp_retention_sweep, hour=2, minute=30),
    ]
    redis_settings = _worker_redis_settings()
    keep_result = 0
    max_jobs = 10
    job_timeout = 300
