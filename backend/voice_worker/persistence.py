from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

import redis.asyncio as redis
import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from agent_core.constants import SalesStage
from agent_core.guardrails import redact_pii
from app.core.config import get_settings
from app.db.models.call import (
    CallAppointment,
    CallOutcome,
    CallQualification,
    CallSession,
    CallUsageMetric,
    ToolExecution,
    TranscriptSegment,
)
from app.repositories.call_repo import CallRepository
from app.schemas.call import TranscriptSegmentOut
from app.services.campaign_service import CampaignService
from app.services.compliance_service import ComplianceService
from app.services.memory_service import MemoryService
from voice_worker.config import WorkerSettings

logger = structlog.get_logger(__name__)
_ACTIVE = {"initiated", "ringing", "in_progress"}


class SessionPersistence:
    """Persist voice events through the same models and services as the API."""

    def __init__(
        self,
        *,
        settings: WorkerSettings,
        call_session_id: uuid.UUID,
        organization_id: uuid.UUID,
        engine: AsyncEngine | None = None,
    ) -> None:
        self._settings = settings
        self._call_session_id = call_session_id
        self._organization_id = organization_id
        self._engine = engine or create_async_engine(settings.database_url)
        self._owns_engine = engine is None
        self._factory = async_sessionmaker(self._engine, expire_on_commit=False)
        self._redis = redis.from_url(settings.redis_url, decode_responses=True)

    def open_session(self) -> AsyncSession:
        return self._factory()

    async def _call(self, session: AsyncSession) -> CallSession:
        call = await session.scalar(
            select(CallSession)
            .where(
                CallSession.id == self._call_session_id,
                CallSession.organization_id == self._organization_id,
            )
            .with_for_update()
        )
        if call is None:
            raise ValueError("Call session is unavailable")
        if call.termination_reason in {"data_erased", "data_expired"}:
            raise ValueError("Call data has been erased")
        return call

    async def _publish(self, event: dict[str, Any]) -> None:
        try:
            await self._redis.publish(f"calls:{self._call_session_id}:events", json.dumps(event))
        except redis.RedisError:
            logger.warning("voice.event_publish_failed", call_id=str(self._call_session_id))

    async def mark_in_progress(self) -> None:
        async with self._factory() as session:
            call = await self._call(session)
            if call.status not in _ACTIVE:
                raise ValueError("This call has already ended")
            call.status = "in_progress"
            call.answered_at = call.answered_at or datetime.now(UTC)
            await session.commit()
        await self._publish(
            {
                "type": "call_state",
                "call_session_id": str(self._call_session_id),
                "status": "in_progress",
            }
        )

    async def update_stage(self, stage: str) -> None:
        SalesStage(stage)
        async with self._factory() as session:
            call = await self._call(session)
            call.current_stage = stage
            await session.commit()
        await self._publish(
            {
                "type": "call_state",
                "call_session_id": str(self._call_session_id),
                "current_stage": stage,
            }
        )

    async def append_transcript(
        self,
        *,
        speaker: str,
        text_content: str,
        is_final: bool = True,
        was_interrupted: bool = False,
        confidence: float | None = None,
    ) -> None:
        if not text_content.strip():
            return
        async with self._factory() as session:
            call = await self._call(session)
            sequence = await CallRepository(session).next_transcript_sequence(
                self._organization_id, call.id
            )
            segment = TranscriptSegment(
                organization_id=self._organization_id,
                call_session_id=call.id,
                sequence_num=sequence,
                speaker=speaker,
                text=redact_pii(text_content.strip(), redact_email_and_secrets=False),
                is_final=is_final,
                was_interrupted=was_interrupted,
                confidence=confidence,
                timestamp_ms=max(
                    0, int((datetime.now(UTC) - call.started_at).total_seconds() * 1000)
                ),
            )
            session.add(segment)
            await session.commit()
            data = TranscriptSegmentOut.model_validate(segment).model_dump(mode="json")
        await self._publish({"type": "transcript_segment", "segment": data})

    async def finalize_call(
        self,
        *,
        status: str,
        termination_reason: str,
        is_qualified: bool = False,
        qualification_score: int = 0,
        qualification_answers: dict[str, Any] | None = None,
        outcome_type: str = "completed",
        objections: list[str] | None = None,
        usage_summary: dict[str, Any] | None = None,
    ) -> None:
        now = datetime.now(UTC)
        async with self._factory() as session:
            call = await self._call(session)
            if call.status in {"failed", "busy", "no_answer"}:
                status, termination_reason = (
                    call.status,
                    call.termination_reason or termination_reason,
                )
                outcome_type = status
            call.status = status
            call.current_stage = SalesStage.COMPLETED.value
            call.termination_reason = termination_reason
            call.ended_at = call.ended_at or now
            call.duration_seconds = max(
                0, int((call.ended_at - (call.answered_at or call.started_at)).total_seconds())
            )
            outcome = await session.scalar(
                select(CallOutcome).where(CallOutcome.call_session_id == call.id)
            )
            if outcome is None:
                outcome = CallOutcome(
                    organization_id=self._organization_id,
                    call_session_id=call.id,
                    outcome_type=outcome_type,
                )
                session.add(outcome)
            outcome.outcome_type = outcome_type
            outcome.objections_json = objections or []
            qualification = await session.scalar(
                select(CallQualification).where(CallQualification.call_session_id == call.id)
            )
            if qualification is None:
                qualification = CallQualification(
                    organization_id=self._organization_id, call_session_id=call.id
                )
                session.add(qualification)
            qualification.answers_json = qualification_answers or {}
            qualification.score = qualification_score
            qualification.is_qualified = is_qualified
            if usage_summary is not None:
                statement = insert(CallUsageMetric).values(
                    organization_id=self._organization_id,
                    call_session_id=call.id,
                    **usage_summary,
                )
                await session.execute(
                    statement.on_conflict_do_update(
                        index_elements=[CallUsageMetric.call_session_id],
                        set_={key: getattr(statement.excluded, key) for key in usage_summary}
                        | {"updated_at": now},
                    )
                )
            await session.flush()
            await CampaignService.reconcile_call_to_campaign(
                session,
                call,
                is_voicemail_amd=termination_reason.startswith("amd_"),
                now_utc=now,
            )
            await session.commit()
        await self._publish(
            {
                "type": "call_state",
                "call_session_id": str(self._call_session_id),
                "status": status,
                "current_stage": "COMPLETED",
                "termination_reason": termination_reason,
            }
        )

    async def record_tool_execution(
        self,
        *,
        tool_name: str,
        provider_type: str,
        idempotency_key: str,
        arguments_json: dict[str, Any],
        result_json: dict[str, Any],
        status: str,
        latency_ms: int,
    ) -> None:
        async with self._factory() as session:
            await self._call(session)
            await session.execute(
                insert(ToolExecution)
                .values(
                    organization_id=self._organization_id,
                    call_session_id=self._call_session_id,
                    tool_name=tool_name,
                    provider_type=provider_type,
                    idempotency_key=idempotency_key,
                    arguments_json=arguments_json,
                    result_json=result_json,
                    status=status,
                    latency_ms=latency_ms,
                )
                .on_conflict_do_nothing(index_elements=[ToolExecution.idempotency_key])
            )
            await session.commit()
        await self._publish(
            {
                "type": "tool_execution",
                "call_session_id": str(self._call_session_id),
                "tool_name": tool_name,
                "provider_type": provider_type,
                "status": status,
                "latency_ms": latency_ms,
            }
        )

    async def record_opt_out(
        self, *, phone_e164: str | None, reason: str, lead_id: uuid.UUID | None = None
    ) -> bool:
        async with self._factory() as session:
            call = await self._call(session)
            phone = call.to_number if call.direction == "outbound" else call.from_number
            if phone_e164 and phone and phone_e164 != phone:
                raise ValueError("Opt-out phone does not match this call")
            if not phone:
                return False
            await ComplianceService(session).record_opt_out(
                organization_id=self._organization_id,
                phone_e164=phone,
                reason=reason,
                lead_id=call.lead_id,
                source_call_id=call.id,
            )
            call.current_stage = SalesStage.CLOSING.value
            await session.commit()
        return True

    async def mark_transferred(self, *, target: str, reason: str) -> None:
        async with self._factory() as session:
            call = await self._call(session)
            call.status = "transferred"
            call.current_stage = SalesStage.HUMAN_HANDOFF.value
            call.termination_reason = "sip_transfer_accepted"
            await session.commit()
        await self.append_transcript(
            speaker="system", text_content=f"SIP transfer accepted: {reason}"
        )
        await self._publish(
            {
                "type": "call_state",
                "call_session_id": str(self._call_session_id),
                "status": "transferred",
                "current_stage": "HUMAN_HANDOFF",
            }
        )

    async def record_appointment(
        self,
        *,
        attendee_name: str,
        scheduled_start: datetime,
        scheduled_end: datetime,
        timezone: str,
        calendar_provider: str,
        attendee_email: str | None = None,
        attendee_phone: str | None = None,
        meeting_title: str = "",
        meeting_url: str | None = None,
        external_event_id: str | None = None,
        notes: str | None = None,
        lead_id: uuid.UUID | None = None,
    ) -> uuid.UUID:
        if (
            not attendee_name.strip()
            or scheduled_start.tzinfo is None
            or scheduled_end <= scheduled_start
        ):
            raise ValueError("Valid attendee and appointment bounds are required")
        async with self._factory() as session:
            call = await self._call(session)
            if lead_id is not None and lead_id != call.lead_id:
                raise ValueError("Appointment lead does not match the call")
            appointment = await session.scalar(
                select(CallAppointment)
                .where(
                    CallAppointment.organization_id == self._organization_id,
                    CallAppointment.call_session_id == call.id,
                    CallAppointment.status == "confirmed",
                )
                .order_by(CallAppointment.created_at.desc())
                .limit(1)
            )
            values = dict(
                attendee_name=attendee_name,
                attendee_email=attendee_email,
                attendee_phone=attendee_phone,
                scheduled_start=scheduled_start,
                scheduled_end=scheduled_end,
                timezone=timezone,
                meeting_title=meeting_title,
                meeting_url=meeting_url,
                calendar_provider=calendar_provider,
                external_event_id=external_event_id,
                notes=notes,
            )
            if appointment is None:
                appointment = CallAppointment(
                    organization_id=self._organization_id,
                    call_session_id=call.id,
                    lead_id=call.lead_id,
                    status="confirmed",
                    **values,
                )
                session.add(appointment)
            else:
                for key, value in values.items():
                    setattr(appointment, key, value)
            await session.commit()
            return appointment.id

    async def record_memory_profile_fact(
        self, *, key: str, value: str, category: str = "preference", confidence: float = 1.0
    ) -> None:
        async with self._factory() as session:
            call = await self._call(session)
            if call.lead_id is None:
                raise ValueError("Persistent memory requires a verified lead")
            await MemoryService(session, get_settings()).set_profile_fact(
                self._organization_id,
                key,
                value,
                lead_id=call.lead_id,
                category=category,
                confidence=confidence,
            )
            await session.commit()

    async def search_memory_semantics(self, query: str, limit: int = 3) -> list[str]:
        async with self._factory() as session:
            call = await self._call(session)
            if call.lead_id is None:
                return []
            hits = await MemoryService(session, get_settings()).search_semantic_memory(
                self._organization_id,
                query,
                lead_id=call.lead_id,
                limit=limit,
            )
            return [item["content"] for item in hits]

    async def close(self) -> None:
        await self._redis.aclose()
        if self._owns_engine:
            await self._engine.dispose()
