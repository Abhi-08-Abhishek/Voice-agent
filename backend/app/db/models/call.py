from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, JSONType, TimestampMixin, UUIDPrimaryKeyMixin, utcnow


class CallJob(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Idempotent background dial job queued for an outbound call."""

    __tablename__ = "call_jobs"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="CASCADE"),
        nullable=False,
    )
    campaign_lead_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("campaign_leads.id", ondelete="CASCADE"),
        nullable=False,
    )
    lead_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
    )
    idempotency_key: Mapped[str] = mapped_column(String(160), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="queued", nullable=False)
    scheduled_for: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)


class CallSession(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Core real-time voice session entity (WebRTC sandbox, inbound SIP, outbound SIP)."""

    __tablename__ = "call_sessions"
    __table_args__ = (
        Index("ix_calls_org_started", "organization_id", "started_at"),
        Index("ix_calls_org_status", "organization_id", "status"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    call_job_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("call_jobs.id", ondelete="SET NULL"),
        nullable=True,
    )
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("campaigns.id", ondelete="SET NULL"),
        nullable=True,
    )
    agent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("agents.id", ondelete="RESTRICT"),
        nullable=False,
    )
    agent_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("agent_versions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    lead_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("leads.id", ondelete="SET NULL"),
        nullable=True,
    )
    telephony_trunk_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("telephony_trunks.id", ondelete="SET NULL"),
        nullable=True,
    )
    direction: Mapped[str] = mapped_column(String(24), nullable=False)
    livekit_room_name: Mapped[str] = mapped_column(String(160), unique=True, nullable=False)
    sip_call_id: Mapped[str | None] = mapped_column(String(160), nullable=True, index=True)
    twilio_call_sid: Mapped[str | None] = mapped_column(String(160), nullable=True, index=True)
    from_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    to_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    language_detected: Mapped[str | None] = mapped_column(String(32), nullable=True)
    current_stage: Mapped[str] = mapped_column(String(64), default="INTRODUCTION", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="initiated", nullable=False)
    termination_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_seconds: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class TranscriptSegment(Base, UUIDPrimaryKeyMixin):
    """Speaker-separated transcript segment for a call session."""

    __tablename__ = "transcript_segments"
    __table_args__ = (Index("ix_transcripts_call_seq", "call_session_id", "sequence_num"),)

    call_session_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("call_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sequence_num: Mapped[int] = mapped_column(Integer, nullable=False)
    speaker: Mapped[str] = mapped_column(String(32), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    is_final: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    was_interrupted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    timestamp_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class CallRecording(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Encrypted object-storage reference for a LiveKit Egress call recording."""

    __tablename__ = "call_recordings"

    call_session_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("call_sessions.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    egress_id: Mapped[str | None] = mapped_column(String(160), nullable=True)
    storage_bucket: Mapped[str] = mapped_column(String(120), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False)
    format: Mapped[str] = mapped_column(String(16), default="ogg", nullable=False)
    duration_seconds: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_encrypted: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    retention_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CallOutcome(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Structured outcome summary generated after a call completes."""

    __tablename__ = "call_outcomes"

    call_session_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("call_sessions.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    outcome_type: Mapped[str] = mapped_column(String(64), nullable=False)
    sentiment: Mapped[str | None] = mapped_column(String(32), nullable=True)
    objections_json: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    next_step: Mapped[str | None] = mapped_column(String(255), nullable=True)
    follow_up_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    qa_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    qa_rubric_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    qa_evaluated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CallQualification(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Structured lead qualification answers collected during a call."""

    __tablename__ = "call_qualifications"

    call_session_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("call_sessions.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    is_qualified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    answers_json: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)


class ToolExecution(Base, UUIDPrimaryKeyMixin):
    """Audited MCP / CRM / internal tool call log."""

    __tablename__ = "tool_executions"
    __table_args__ = (Index("ix_tool_exec_call", "call_session_id", "executed_at"),)

    call_session_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("call_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    tool_name: Mapped[str] = mapped_column(String(120), nullable=False)
    provider_type: Mapped[str] = mapped_column(String(32), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(160), unique=True, nullable=False)
    arguments_json: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    result_json: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    executed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class CallUsageMetric(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Measured telemetry, turn latency percentiles, and provider usage units."""

    __tablename__ = "call_usage_metrics"

    call_session_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("call_sessions.id", ondelete="CASCADE"),
        unique=True,
        nullable=False,
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    stt_provider: Mapped[str | None] = mapped_column(String(64), nullable=True)
    stt_seconds: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    llm_provider: Mapped[str | None] = mapped_column(String(64), nullable=True)
    llm_model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    llm_input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    llm_output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    tts_provider: Mapped[str | None] = mapped_column(String(64), nullable=True)
    tts_characters: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sip_minutes: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    p50_turn_latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    p95_turn_latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    measured_cost_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    cost_is_estimated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class CallAppointment(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Scheduled appointment/demo booked during a live call session."""

    __tablename__ = "call_appointments"
    __table_args__ = (Index("ix_call_appt_org", "organization_id", "scheduled_start"),)

    call_session_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("call_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    lead_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("leads.id", ondelete="SET NULL"),
        nullable=True,
    )
    attendee_name: Mapped[str] = mapped_column(String(160), nullable=False)
    attendee_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    attendee_phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    scheduled_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    scheduled_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata", nullable=False)
    meeting_title: Mapped[str] = mapped_column(String(255), nullable=False)
    meeting_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    calendar_provider: Mapped[str] = mapped_column(
        String(32), default="google_calendar", nullable=False
    )
    external_event_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="confirmed", nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
