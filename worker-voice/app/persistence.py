from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime
from typing import Any

import redis.asyncio as aioredis
import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import WorkerSettings

logger = structlog.get_logger(__name__)


_CARD_RE = re.compile(r"\b(?:\d[ -]*?){13,19}\b")
_SSN_RE = re.compile(r"\b\d{3}[-\s]\d{2}[-\s]\d{4}\b")
_AADHAAR_RE = re.compile(r"\b\d{4}[-\s]\d{4}[-\s]\d{4}\b")


def _redact_pii(text: str) -> str:
    if not text:
        return ""

    def _mask_card(m: re.Match[str]) -> str:
        d = re.sub(r"\D", "", m.group(0))
        return f"[CARD_REDACTED_...{d[-4:]}]" if 13 <= len(d) <= 19 else m.group(0)

    cleaned = _CARD_RE.sub(_mask_card, text)
    cleaned = _SSN_RE.sub("[SSN_REDACTED]", cleaned)
    cleaned = _AADHAAR_RE.sub("[AADHAAR_REDACTED]", cleaned)
    return cleaned


class SessionPersistence:
    """Async non-blocking writer for call status, transcripts, outcomes, and live Redis events."""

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
        self._factory = async_sessionmaker(
            bind=self._engine, class_=AsyncSession, expire_on_commit=False
        )
        self._seq_counter = 0
        self._started_at = datetime.now(UTC)
        self._redis: aioredis.Redis | None = None

    async def _get_redis(self) -> aioredis.Redis | None:
        if self._redis is not None:
            return self._redis
        try:
            client = aioredis.from_url(self._settings.redis_url, decode_responses=True)
            await client.ping()
            self._redis = client
            return client
        except Exception:
            return None

    async def _publish(self, payload: dict[str, Any]) -> None:
        client = await self._get_redis()
        if not client:
            return
        try:
            await client.publish(
                f"calls:{self._call_session_id}:events",
                json.dumps(payload),
            )
        except Exception as exc:
            logger.debug("redis.publish_skipped", error=str(exc))

    async def mark_in_progress(self) -> None:
        now = datetime.now(UTC)
        self._started_at = now
        async with self._factory() as session:
            await session.execute(
                text(
                    "UPDATE call_sessions "
                    "SET status = 'in_progress', answered_at = :now, updated_at = :now "
                    "WHERE id = :cid AND organization_id = :org_id"
                ),
                {
                    "now": now,
                    "cid": str(self._call_session_id),
                    "org_id": str(self._organization_id),
                },
            )
            await session.commit()
        await self._publish(
            {
                "type": "call_state",
                "call_session_id": str(self._call_session_id),
                "status": "in_progress",
                "current_stage": "INTRODUCTION",
            }
        )

    async def update_stage(self, stage: str) -> None:
        now = datetime.now(UTC)
        async with self._factory() as session:
            await session.execute(
                text(
                    "UPDATE call_sessions "
                    "SET current_stage = :stage, updated_at = :now "
                    "WHERE id = :cid AND organization_id = :org_id"
                ),
                {
                    "stage": stage,
                    "now": now,
                    "cid": str(self._call_session_id),
                    "org_id": str(self._organization_id),
                },
            )
            await session.commit()
        await self._publish(
            {
                "type": "call_state",
                "call_session_id": str(self._call_session_id),
                "status": "in_progress",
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
        self._seq_counter += 1
        seq = self._seq_counter
        seg_id = uuid.uuid4()
        now = datetime.now(UTC)
        timestamp_ms = int((now - self._started_at).total_seconds() * 1000)

        clean_sanitized_text = _redact_pii(text_content.strip())
        async with self._factory() as session:
            await session.execute(
                text(
                    "INSERT INTO transcript_segments "
                    "(id, call_session_id, organization_id, sequence_num, speaker, text, "
                    "is_final, was_interrupted, confidence, timestamp_ms, created_at) "
                    "VALUES (:id, :cid, :org_id, :seq, :speaker, :text, :is_final, "
                    ":was_interrupted, :confidence, :ts_ms, :created_at)"
                ),
                {
                    "id": str(seg_id),
                    "cid": str(self._call_session_id),
                    "org_id": str(self._organization_id),
                    "seq": seq,
                    "speaker": speaker,
                    "text": clean_sanitized_text,
                    "is_final": is_final,
                    "was_interrupted": was_interrupted,
                    "confidence": confidence,
                    "ts_ms": max(timestamp_ms, 0),
                    "created_at": now,
                },
            )
            await session.commit()

        await self._publish(
            {
                "type": "transcript_segment",
                "segment": {
                    "id": str(seg_id),
                    "call_session_id": str(self._call_session_id),
                    "sequence_num": seq,
                    "speaker": speaker,
                    "text": clean_sanitized_text,
                    "is_final": is_final,
                    "was_interrupted": was_interrupted,
                    "confidence": confidence,
                    "timestamp_ms": max(timestamp_ms, 0),
                    "created_at": now.isoformat(),
                },
            }
        )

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
        duration_seconds = max(int((now - self._started_at).total_seconds()), 0)
        async with self._factory() as session:
            await session.execute(
                text(
                    "UPDATE call_sessions "
                    "SET status = :status, termination_reason = :reason, "
                    "ended_at = :now, duration_seconds = :dur, updated_at = :now "
                    "WHERE id = :cid AND organization_id = :org_id"
                ),
                {
                    "status": status,
                    "reason": termination_reason,
                    "now": now,
                    "dur": duration_seconds,
                    "cid": str(self._call_session_id),
                    "org_id": str(self._organization_id),
                },
            )

            for table in ("call_qualifications", "call_outcomes", "call_usage_metrics"):
                await session.execute(
                    text(
                        f"DELETE FROM {table} "
                        "WHERE call_session_id = :cid AND organization_id = :org_id"
                    ),
                    {
                        "cid": str(self._call_session_id),
                        "org_id": str(self._organization_id),
                    },
                )

            await session.execute(
                text(
                    "INSERT INTO call_qualifications "
                    "(id, call_session_id, organization_id, is_qualified, score, "
                    "answers_json, created_at, updated_at) "
                    "VALUES (:id, :cid, :org_id, :qual, :score, :ans, :now, :now)"
                ),
                {
                    "id": str(uuid.uuid4()),
                    "cid": str(self._call_session_id),
                    "org_id": str(self._organization_id),
                    "qual": is_qualified,
                    "score": qualification_score,
                    "ans": json.dumps(qualification_answers or {}),
                    "now": now,
                },
            )

            await session.execute(
                text(
                    "INSERT INTO call_outcomes "
                    "(id, call_session_id, organization_id, outcome_type, "
                    "objections_json, created_at, updated_at) "
                    "VALUES (:id, :cid, :org_id, :otype, :obj, :now, :now)"
                ),
                {
                    "id": str(uuid.uuid4()),
                    "cid": str(self._call_session_id),
                    "org_id": str(self._organization_id),
                    "otype": outcome_type,
                    "obj": json.dumps(objections or []),
                    "now": now,
                },
            )

            if usage_summary:
                usage_params = {
                    "id": str(uuid.uuid4()),
                    "cid": str(self._call_session_id),
                    "org_id": str(self._organization_id),
                    "stt_p": usage_summary.get("stt_provider"),
                    "stt_s": float(usage_summary.get("stt_seconds", 0.0)),
                    "llm_p": usage_summary.get("llm_provider"),
                    "llm_m": usage_summary.get("llm_model"),
                    "in_tok": int(usage_summary.get("llm_input_tokens", 0)),
                    "out_tok": int(usage_summary.get("llm_output_tokens", 0)),
                    "tts_p": usage_summary.get("tts_provider"),
                    "tts_ch": int(usage_summary.get("tts_characters", 0)),
                    "sip_min": float(usage_summary.get("sip_minutes", 0.0)),
                    "p50": usage_summary.get("p50_turn_latency_ms"),
                    "p95": usage_summary.get("p95_turn_latency_ms"),
                    "cost": float(usage_summary.get("measured_cost_usd", 0.0)),
                    "est": bool(usage_summary.get("cost_is_estimated", True)),
                    "now": now,
                }
                try:
                    async with session.begin_nested():
                        await session.execute(
                            text(
                                "INSERT INTO call_usage_metrics "
                                "(id, call_session_id, organization_id, stt_provider, stt_seconds, "
                                "llm_provider, llm_model, llm_input_tokens, llm_output_tokens, "
                                "tts_provider, tts_characters, sip_minutes, "
                                "p50_turn_latency_ms, p95_turn_latency_ms, "
                                "measured_cost_usd, cost_is_estimated, created_at, updated_at) "
                                "VALUES (:id, :cid, :org_id, :stt_p, :stt_s, :llm_p, :llm_m, "
                                ":in_tok, :out_tok, :tts_p, :tts_ch, :sip_min, :p50, :p95, "
                                ":cost, :est, :now, :now)"
                            ),
                            usage_params,
                        )
                except Exception:
                    await session.execute(
                        text(
                            "INSERT INTO call_usage_metrics "
                            "(id, call_session_id, organization_id, stt_provider, stt_seconds, "
                            "llm_provider, llm_model, llm_input_tokens, llm_output_tokens, "
                            "tts_provider, tts_characters, sip_minutes, measured_cost_usd, "
                            "cost_is_estimated, created_at, updated_at) "
                            "VALUES (:id, :cid, :org_id, :stt_p, :stt_s, :llm_p, :llm_m, "
                            ":in_tok, :out_tok, :tts_p, :tts_ch, :sip_min, :cost, :est, :now, :now)"
                        ),
                        usage_params,
                    )

            try:
                async with session.begin_nested():
                    camp_row = (
                        await session.execute(
                            text(
                                "SELECT campaign_id FROM call_sessions "
                                "WHERE id = :cid AND organization_id = :org_id"
                            ),
                            {
                                "cid": str(self._call_session_id),
                                "org_id": str(self._organization_id),
                            },
                        )
                    ).mappings().first()
                    if camp_row and camp_row.get("campaign_id"):
                        new_state = (
                            "opted_out"
                            if outcome_type == "opted_out"
                            else ("completed" if status in {"completed", "transferred"} else None)
                        )
                        if new_state:
                            await session.execute(
                                text(
                                    "UPDATE campaign_leads "
                                    "SET state = :state, next_attempt_at = NULL, updated_at = :now "
                                    "WHERE campaign_id = :camp_id AND organization_id = :org_id "
                                    "AND last_call_id = :cid"
                                ),
                                {
                                    "state": new_state,
                                    "now": now,
                                    "camp_id": str(camp_row["campaign_id"]),
                                    "org_id": str(self._organization_id),
                                    "cid": str(self._call_session_id),
                                },
                            )
            except Exception:
                pass

            # --- Tier 3 Episodic Memory Auto-Log ---
            try:
                async with session.begin_nested():
                    lead_row = (
                        await session.execute(
                            text(
                                "SELECT lead_id, caller_phone_e164 FROM call_sessions "
                                "WHERE id = :cid AND organization_id = :org_id"
                            ),
                            {
                                "cid": str(self._call_session_id),
                                "org_id": str(self._organization_id),
                            },
                        )
                    ).mappings().first()
                    ep_lead_id = str(lead_row["lead_id"]) if lead_row and lead_row["lead_id"] else None
                    ep_phone = str(lead_row["caller_phone_e164"]) if lead_row and lead_row["caller_phone_e164"] else self._remote_phone

                    ep_summary = f"Call completed ({duration_seconds}s). Outcome: {outcome_type}."
                    if is_qualified:
                        ep_summary += f" Qualified (score {qualification_score})."
                    if objections:
                        ep_summary += f" Objections: {', '.join(objections)}."

                    sentiment = "positive" if is_qualified else ("negative" if objections else "neutral")

                    await session.execute(
                        text(
                            "INSERT INTO lead_memory_episodics "
                            "(id, organization_id, lead_id, phone_e164, call_session_id, "
                            "episode_date, call_duration_seconds, summary, customer_sentiment, "
                            "objections_logged, created_at, updated_at) "
                            "VALUES (:id, :org_id, :lid, :phone, :cid, :edate, :dur, :summ, "
                            ":sent, :objs, :now, :now) "
                            "ON CONFLICT (call_session_id) DO UPDATE SET "
                            "summary = EXCLUDED.summary, call_duration_seconds = EXCLUDED.call_duration_seconds, "
                            "customer_sentiment = EXCLUDED.customer_sentiment, updated_at = EXCLUDED.updated_at"
                        ),
                        {
                            "id": str(uuid.uuid4()),
                            "org_id": str(self._organization_id),
                            "lid": ep_lead_id,
                            "phone": ep_phone,
                            "cid": str(self._call_session_id),
                            "edate": now.date(),
                            "dur": duration_seconds,
                            "summ": ep_summary,
                            "sent": sentiment,
                            "objs": json.dumps(objections or []),
                            "now": now,
                        },
                    )
            except Exception:
                pass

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

    async def get_existing_tool_execution(self, idempotency_key: str) -> dict[str, Any] | None:
        """Return an existing succeeded tool execution for idempotent replay safety."""
        async with self._factory() as session:
            row = (
                await session.execute(
                    text(
                        "SELECT status, result_json FROM tool_executions "
                        "WHERE idempotency_key = :ikey AND organization_id = :org_id"
                    ),
                    {"ikey": idempotency_key, "org_id": str(self._organization_id)},
                )
            ).mappings().first()
            if not row or row["status"] != "success":
                return None
            raw = row["result_json"]
            if isinstance(raw, str):
                try:
                    return json.loads(raw)
                except json.JSONDecodeError:
                    return {"text": raw}
            return dict(raw) if isinstance(raw, dict) else {"result": raw}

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
        """Persist an audited tool execution row and emit a live Redis event."""
        now = datetime.now(UTC)
        async with self._factory() as session:
            await session.execute(
                text(
                    "INSERT INTO tool_executions "
                    "(id, call_session_id, organization_id, tool_name, provider_type, "
                    "idempotency_key, arguments_json, result_json, status, latency_ms, "
                    "executed_at) VALUES "
                    "(:id, :cid, :org_id, :tname, :ptype, :ikey, :args, :res, :status, "
                    ":lat, :now)"
                ),
                {
                    "id": str(uuid.uuid4()),
                    "cid": str(self._call_session_id),
                    "org_id": str(self._organization_id),
                    "tname": tool_name,
                    "ptype": provider_type,
                    "ikey": idempotency_key,
                    "args": json.dumps(arguments_json, default=str),
                    "res": json.dumps(result_json, default=str),
                    "status": status,
                    "lat": int(latency_ms),
                    "now": now,
                },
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
        self,
        *,
        phone_e164: str | None,
        reason: str,
        lead_id: uuid.UUID | None = None,
    ) -> bool:
        """Persist immediate DND suppression and revoked voice consent during a live call."""
        now = datetime.now(UTC)
        async with self._factory() as session:
            resolved_phone = phone_e164
            resolved_lead_id = lead_id
            if not resolved_phone:
                try:
                    call_row = (
                        await session.execute(
                            text(
                                "SELECT direction, from_number, to_number, lead_id "
                                "FROM call_sessions "
                                "WHERE id = :cid AND organization_id = :org_id"
                            ),
                            {
                                "cid": str(self._call_session_id),
                                "org_id": str(self._organization_id),
                            },
                        )
                    ).mappings().first()
                    if call_row:
                        direction = str(call_row.get("direction") or "")
                        resolved_phone = (
                            call_row.get("from_number")
                            if direction == "inbound"
                            else call_row.get("to_number")
                        )
                        if not resolved_lead_id and call_row.get("lead_id"):
                            resolved_lead_id = uuid.UUID(str(call_row["lead_id"]))
                except Exception:
                    resolved_phone = None

            if not resolved_phone:
                await session.execute(
                    text(
                        "UPDATE call_sessions SET current_stage = 'CLOSING', updated_at = :now "
                        "WHERE id = :cid AND organization_id = :org_id"
                    ),
                    {
                        "now": now,
                        "cid": str(self._call_session_id),
                        "org_id": str(self._organization_id),
                    },
                )
                await session.commit()
                return False

            if resolved_lead_id is None:
                lead_row = (
                    await session.execute(
                        text(
                            "SELECT id FROM leads "
                            "WHERE organization_id = :org_id AND phone_e164 = :phone "
                            "AND deleted_at IS NULL LIMIT 1"
                        ),
                        {"org_id": str(self._organization_id), "phone": resolved_phone},
                    )
                ).mappings().first()
                if lead_row:
                    resolved_lead_id = uuid.UUID(str(lead_row["id"]))

            if resolved_lead_id is not None:
                await session.execute(
                    text(
                        "UPDATE leads SET status = 'opted_out', updated_at = :now "
                        "WHERE id = :lid AND organization_id = :org_id"
                    ),
                    {
                        "now": now,
                        "lid": str(resolved_lead_id),
                        "org_id": str(self._organization_id),
                    },
                )

            existing_sup = (
                await session.execute(
                    text(
                        "SELECT id FROM suppression_list "
                        "WHERE organization_id = :org_id AND phone_e164 = :phone"
                    ),
                    {"org_id": str(self._organization_id), "phone": resolved_phone},
                )
            ).mappings().first()
            if existing_sup:
                await session.execute(
                    text(
                        "UPDATE suppression_list "
                        "SET reason = :reason, source_call_id = :cid, suppressed_at = :now "
                        "WHERE id = :sid AND organization_id = :org_id"
                    ),
                    {
                        "reason": reason,
                        "cid": str(self._call_session_id),
                        "now": now,
                        "sid": str(existing_sup["id"]),
                        "org_id": str(self._organization_id),
                    },
                )
            else:
                await session.execute(
                    text(
                        "INSERT INTO suppression_list "
                        "(id, organization_id, phone_e164, reason, source_call_id, suppressed_at) "
                        "VALUES (:id, :org_id, :phone, :reason, :cid, :now)"
                    ),
                    {
                        "id": str(uuid.uuid4()),
                        "org_id": str(self._organization_id),
                        "phone": resolved_phone,
                        "reason": reason,
                        "cid": str(self._call_session_id),
                        "now": now,
                    },
                )

            await session.execute(
                text(
                    "INSERT INTO consent_records "
                    "(id, organization_id, lead_id, phone_e164, channel, consent_type, "
                    "granted, source, proof_reference, recorded_at) "
                    "VALUES (:id, :org_id, :lid, :phone, 'voice', 'outbound_sales', "
                    "FALSE, :reason, :cid, :now)"
                ),
                {
                    "id": str(uuid.uuid4()),
                    "org_id": str(self._organization_id),
                    "lid": str(resolved_lead_id) if resolved_lead_id else None,
                    "phone": resolved_phone,
                    "reason": reason,
                    "cid": str(self._call_session_id),
                    "now": now,
                },
            )
            await session.execute(
                text(
                    "UPDATE call_sessions SET current_stage = 'CLOSING', updated_at = :now "
                    "WHERE id = :cid AND organization_id = :org_id"
                ),
                {
                    "now": now,
                    "cid": str(self._call_session_id),
                    "org_id": str(self._organization_id),
                },
            )
            await session.commit()

        await self._publish(
            {
                "type": "compliance_opt_out",
                "call_session_id": str(self._call_session_id),
                "phone_e164": resolved_phone,
                "reason": reason,
            }
        )
        return True

    async def mark_transferred(
        self,
        *,
        target: str,
        reason: str,
    ) -> None:
        """Record SIP transfer / human handoff state and notify Live Calls listeners."""
        now = datetime.now(UTC)
        async with self._factory() as session:
            await session.execute(
                text(
                    "UPDATE call_sessions "
                    "SET status = 'transferred', current_stage = 'HUMAN_HANDOFF', "
                    "termination_reason = :reason, updated_at = :now "
                    "WHERE id = :cid AND organization_id = :org_id"
                ),
                {
                    "reason": f"sip_transfer:{target}",
                    "now": now,
                    "cid": str(self._call_session_id),
                    "org_id": str(self._organization_id),
                },
            )
            await session.commit()

        await self.append_transcript(
            speaker="system",
            text_content=f"SIP transfer triggered to {target} ({reason}).",
            is_final=True,
        )
        await self._publish(
            {
                "type": "call_state",
                "call_session_id": str(self._call_session_id),
                "status": "transferred",
                "current_stage": "HUMAN_HANDOFF",
                "termination_reason": f"sip_transfer:{target}",
            }
        )

    async def record_appointment(
        self,
        *,
        attendee_name: str,
        attendee_email: str | None = None,
        attendee_phone: str | None = None,
        scheduled_start: datetime,
        scheduled_end: datetime,
        timezone: str = "Asia/Kolkata",
        meeting_title: str = "Product Demo & Consultation",
        meeting_url: str | None = None,
        calendar_provider: str = "google_calendar",
        external_event_id: str | None = None,
        notes: str | None = None,
        lead_id: uuid.UUID | None = None,
    ) -> uuid.UUID:
        """Persist a confirmed appointment booked during a live conversation."""
        now = datetime.now(UTC)
        appt_id = uuid.uuid4()
        async with self._factory() as session:
            await session.execute(
                text(
                    "INSERT INTO call_appointments "
                    "(id, call_session_id, organization_id, lead_id, attendee_name, "
                    "attendee_email, attendee_phone, scheduled_start, scheduled_end, "
                    "timezone, meeting_title, meeting_url, calendar_provider, "
                    "external_event_id, status, notes, created_at, updated_at) "
                    "VALUES (:id, :cid, :org_id, :lid, :name, :email, :phone, "
                    ":start, :end, :tz, :title, :url, :provider, :ext_id, 'confirmed', "
                    ":notes, :now, :now)"
                ),
                {
                    "id": str(appt_id),
                    "cid": str(self._call_session_id),
                    "org_id": str(self._organization_id),
                    "lid": str(lead_id) if lead_id else None,
                    "name": attendee_name,
                    "email": attendee_email,
                    "phone": attendee_phone,
                    "start": scheduled_start,
                    "end": scheduled_end,
                    "tz": timezone,
                    "title": meeting_title,
                    "url": meeting_url,
                    "provider": calendar_provider,
                    "ext_id": external_event_id,
                    "notes": notes,
                    "now": now,
                },
            )
            # Advance stage on call session
            await session.execute(
                text(
                    "UPDATE call_sessions "
                    "SET current_stage = 'APPOINTMENT', updated_at = :now "
                    "WHERE id = :cid AND organization_id = :org_id"
                ),
                {
                    "cid": str(self._call_session_id),
                    "org_id": str(self._organization_id),
                    "now": now,
                },
            )
            await session.commit()

        await self._publish(
            {
                "type": "appointment_booked",
                "call_session_id": str(self._call_session_id),
                "appointment_id": str(appt_id),
                "scheduled_start": scheduled_start.isoformat(),
                "meeting_url": meeting_url,
                "attendee_name": attendee_name,
            }
        )
        return appt_id

    async def record_memory_profile_fact(
        self,
        *,
        key: str,
        value: str,
        category: str = "preference",
        confidence: float = 1.0,
    ) -> None:
        """Persist or update a Tier 1 caller profile preference in real time."""
        now = datetime.now(UTC)
        clean_key = key.strip().lower()
        async with self._factory() as session:
            lead_row = (
                await session.execute(
                    text(
                        "SELECT lead_id, caller_phone_e164 FROM call_sessions "
                        "WHERE id = :cid AND organization_id = :org_id"
                    ),
                    {
                        "cid": str(self._call_session_id),
                        "org_id": str(self._organization_id),
                    },
                )
            ).mappings().first()
            lead_id = str(lead_row["lead_id"]) if lead_row and lead_row["lead_id"] else None
            phone = (
                str(lead_row["caller_phone_e164"])
                if lead_row and lead_row["caller_phone_e164"]
                else self._remote_phone
            )

            # Check if exists
            existing = (
                await session.execute(
                    text(
                        "SELECT id FROM lead_memory_profiles "
                        "WHERE organization_id = :org_id AND key = :k "
                        "AND (lead_id = :lid OR phone_e164 = :phone) LIMIT 1"
                    ),
                    {
                        "org_id": str(self._organization_id),
                        "k": clean_key,
                        "lid": lead_id,
                        "phone": phone,
                    },
                )
            ).mappings().first()

            if existing:
                await session.execute(
                    text(
                        "UPDATE lead_memory_profiles "
                        "SET value = :v, category = :cat, confidence = :conf, updated_at = :now "
                        "WHERE id = :id"
                    ),
                    {
                        "id": str(existing["id"]),
                        "v": value.strip(),
                        "cat": category,
                        "conf": float(confidence),
                        "now": now,
                    },
                )
            else:
                await session.execute(
                    text(
                        "INSERT INTO lead_memory_profiles "
                        "(id, organization_id, lead_id, phone_e164, key, value, category, confidence, created_at, updated_at) "
                        "VALUES (:id, :org_id, :lid, :phone, :k, :v, :cat, :conf, :now, :now)"
                    ),
                    {
                        "id": str(uuid.uuid4()),
                        "org_id": str(self._organization_id),
                        "lid": lead_id,
                        "phone": phone,
                        "k": clean_key,
                        "v": value.strip(),
                        "cat": category,
                        "conf": float(confidence),
                        "now": now,
                    },
                )
            await session.commit()

    async def search_memory_semantics(self, query: str, limit: int = 3) -> list[str]:
        """Search Tier 2 long-term semantic knowledge for this caller."""
        async with self._factory() as session:
            lead_row = (
                await session.execute(
                    text(
                        "SELECT lead_id, caller_phone_e164 FROM call_sessions "
                        "WHERE id = :cid AND organization_id = :org_id"
                    ),
                    {
                        "cid": str(self._call_session_id),
                        "org_id": str(self._organization_id),
                    },
                )
            ).mappings().first()
            lead_id = str(lead_row["lead_id"]) if lead_row and lead_row["lead_id"] else None
            phone = (
                str(lead_row["caller_phone_e164"])
                if lead_row and lead_row["caller_phone_e164"]
                else self._remote_phone
            )

            rows = (
                await session.execute(
                    text(
                        "SELECT content FROM lead_memory_semantics "
                        "WHERE organization_id = :org_id AND is_active = TRUE "
                        "AND (lead_id = :lid OR phone_e164 = :phone) "
                        "ORDER BY created_at DESC LIMIT :lim"
                    ),
                    {
                        "org_id": str(self._organization_id),
                        "lid": lead_id,
                        "phone": phone,
                        "lim": limit,
                    },
                )
            ).scalars().all()
            return [str(r) for r in rows]

    async def close(self) -> None:
        if self._redis is not None:
            await self._redis.aclose()
            self._redis = None
        if self._owns_engine:
            await self._engine.dispose()
