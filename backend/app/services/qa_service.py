from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agent_core.prompts import QA_JUDGE_SYSTEM_PROMPT, normalize_qa_judge_payload
from app.core.config import Settings, get_settings
from app.core.exceptions import NotFoundError, ValidationDomainError
from app.db.models.agent import AgentVersion
from app.db.models.call import (
    CallAppointment,
    CallOutcome,
    CallQualification,
    ToolExecution,
)
from app.repositories.call_repo import CallRepository
from app.services.llm_client import invoke_llm_chat, resolve_org_llm_credentials

logger = structlog.get_logger(__name__)


class CallQAService:
    """Automated LLM-as-a-Judge post-call quality scoring and compliance evaluator."""

    def __init__(self, session: AsyncSession, settings: Settings | None = None) -> None:
        self._session = session
        self._settings = settings or get_settings()
        self._call_repo = CallRepository(session)

    async def evaluate_call_session(
        self,
        organization_id: uuid.UUID,
        call_id: uuid.UUID,
        *,
        raise_on_empty: bool = True,
    ) -> dict[str, Any]:
        """Execute LLM-as-a-Judge evaluation using real transcript & tool evidence."""
        call = await self._call_repo.get_call(organization_id, call_id)
        if not call:
            raise NotFoundError("Call session not found")

        if call.status not in {"completed", "transferred"} or call.termination_reason in {
            "data_erased",
            "data_expired",
        }:
            return {"evaluated": False, "reason": "session_not_eligible"}
        from sqlalchemy import text

        lock_key = int.from_bytes(call_id.bytes[8:], "big", signed=True)
        if not await self._session.scalar(
            text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": lock_key}
        ):
            return {"evaluated": False, "reason": "already_running"}
        existing = await self._session.scalar(
            select(CallOutcome).where(
                CallOutcome.call_session_id == call_id,
                CallOutcome.organization_id == organization_id,
            )
        )
        if existing and existing.qa_evaluated_at:
            return {"evaluated": True, "reason": "already_evaluated"}
        transcripts = await self._call_repo.list_transcripts(organization_id, call_id)
        if not transcripts:
            if raise_on_empty:
                raise ValidationDomainError(
                    "Cannot evaluate QA on a call session with zero transcript segments"
                )
            return {
                "evaluated": False,
                "reason": "no_transcripts",
                "call_session_id": str(call.id),
            }

        dialogue_lines = [
            f"{seg.speaker.capitalize()}{' [interrupted]' if seg.was_interrupted else ''}: "
            f"{seg.text}"
            for seg in transcripts
        ]

        tool_rows = (
            (
                await self._session.execute(
                    select(ToolExecution)
                    .where(
                        ToolExecution.organization_id == organization_id,
                        ToolExecution.call_session_id == call.id,
                    )
                    .order_by(ToolExecution.executed_at.asc())
                )
            )
            .scalars()
            .all()
        )

        blocked_guardrails = [
            t for t in tool_rows if t.tool_name == "output_guardrail" or t.status == "blocked"
        ]
        tool_evidence = [
            f"- {t.tool_name} ({t.provider_type}) status={t.status}" for t in tool_rows[:12]
        ]
        appt_count = len(
            (
                await self._session.execute(
                    select(CallAppointment.id).where(
                        CallAppointment.organization_id == organization_id,
                        CallAppointment.call_session_id == call.id,
                    )
                )
            ).all()
        )
        qual_row = (
            await self._session.execute(
                select(CallQualification).where(
                    CallQualification.organization_id == organization_id,
                    CallQualification.call_session_id == call.id,
                )
            )
        ).scalar_one_or_none()
        version_row = (
            await self._session.execute(
                select(AgentVersion).where(AgentVersion.id == call.agent_version_id)
            )
        ).scalar_one_or_none()

        provider_key, api_key, default_model = await resolve_org_llm_credentials(
            self._session,
            self._settings,
            organization_id=organization_id,
            provider_id=version_row.llm_provider_id if version_row else None,
            provider_key=version_row.llm_provider_key if version_row else None,
        )
        if version_row is None:
            raise ValidationDomainError("The call's agent version is unavailable")
        judge_model = (
            default_model
            if version_row.engine_mode == "realtime_multimodal"
            else version_row.llm_model
        )

        evidence_block = (
            f"Call Direction: {call.direction} | Status: {call.status} | Duration: "
            f"{call.duration_seconds}s\n"
            f"Booked Appointments: {appt_count}\n"
            f"Qualification Captured: {bool(qual_row and qual_row.is_qualified)} "
            f"(score={qual_row.score if qual_row else 'none'})\n"
            f"Guardrail Blocks Triggered: {len(blocked_guardrails)}\n"
            f"Tools Executed:\n" + ("\n".join(tool_evidence) if tool_evidence else "- None")
        )

        raw_judge = await invoke_llm_chat(
            provider_key=provider_key,
            api_key=api_key,
            model=judge_model,
            temperature=0.0,
            messages=[
                {"role": "system", "content": QA_JUDGE_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": f"{evidence_block}\n\nTranscript:\n" + "\n".join(dialogue_lines),
                },
            ],
            max_tokens=700,
            json_mode=True,
        )

        try:
            graded = normalize_qa_judge_payload(
                raw_judge,
                blocked_guardrails_count=len(blocked_guardrails),
                opt_out_detected=any(t.tool_name == "record_opt_out" for t in tool_rows),
                turns_evaluated=len(transcripts),
                judge_provider=provider_key,
                judge_model=judge_model,
            )
        except (json.JSONDecodeError, ValueError) as exc:
            raise ValidationDomainError(f"QA judge LLM returned invalid scorecard: {exc}") from exc

        await self._session.refresh(call, with_for_update=True)
        if call.termination_reason in {"data_erased", "data_expired"}:
            return {"evaluated": False, "reason": "session_erased"}
        now = datetime.now(UTC)
        outcome_stmt = select(CallOutcome).where(CallOutcome.call_session_id == call.id)
        outcome = (await self._session.execute(outcome_stmt)).scalar_one_or_none()
        inferred_outcome_type = (
            "opted_out"
            if graded["sentiment"] == "opted_out"
            else ("appointment_booked" if appt_count > 0 else "completed")
        )
        if not outcome:
            outcome = CallOutcome(
                id=uuid.uuid4(),
                call_session_id=call.id,
                organization_id=organization_id,
                outcome_type=inferred_outcome_type,
                sentiment=graded["sentiment"],
                objections_json=graded["objections"],
                summary=graded["summary"] or None,
                next_step=graded["next_step"],
                qa_score=graded["overall_score"],
                qa_rubric_json=graded["rubric_json"],
                qa_evaluated_at=now,
                created_at=now,
                updated_at=now,
            )
            self._session.add(outcome)
        else:
            outcome.sentiment = graded["sentiment"]
            if graded["objections"]:
                outcome.objections_json = graded["objections"]
            if graded["summary"]:
                outcome.summary = graded["summary"]
            if graded["next_step"]:
                outcome.next_step = graded["next_step"]
            outcome.qa_score = graded["overall_score"]
            outcome.qa_rubric_json = graded["rubric_json"]
            outcome.qa_evaluated_at = now
            outcome.updated_at = now

        await self._session.commit()

        return {
            "evaluated": True,
            "call_session_id": str(call.id),
            "compliance_score": graded["compliance_score"],
            "grounding_score": graded["grounding_score"],
            "objection_score": graded["objection_score"],
            "closing_score": graded["closing_score"],
            "overall_score": graded["overall_score"],
            "is_qualified": bool(qual_row and qual_row.is_qualified),
            "sentiment": graded["sentiment"],
            "objections": graded["objections"],
            "flagged_issues": graded["flagged_issues"],
            "summary": graded["summary"],
            "next_step": graded["next_step"],
            "judge_model": judge_model,
            "evaluated_at": now.isoformat(),
        }


async def schedule_call_qa_evaluation(
    organization_id: uuid.UUID, call_session_id: uuid.UUID, settings: Settings
) -> None:
    from app.services.background_jobs import enqueue_job

    await enqueue_job(
        settings,
        "evaluate_call_qa",
        str(organization_id),
        str(call_session_id),
        job_id=f"evaluate_call_qa:{call_session_id}",
    )
