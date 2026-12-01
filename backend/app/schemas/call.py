from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.knowledge import KnowledgeGraphMatchOut, KnowledgeSearchMatchOut


class ChatCardOut(BaseModel):
    entity_key: str
    title: str
    subtitle: str
    entity_type: str
    price: float | None = None
    currency: str | None = None
    in_stock: bool | None = None
    action_url: str | None = None
    relations: list[dict[str, Any]] = Field(default_factory=list)


class SandboxChatRequest(BaseModel):
    agent_id: uuid.UUID
    message: str = Field(min_length=1, max_length=4000)
    call_session_id: uuid.UUID | None = None
    lead_id: uuid.UUID | None = None


class ToolExecutionTraceOut(BaseModel):
    tool_name: str
    provider_type: str
    status: str
    latency_ms: int


class SandboxChatOut(BaseModel):
    call_session_id: uuid.UUID
    reply: str
    cards: list[ChatCardOut] = Field(default_factory=list)
    retrieval_mode: str
    rag_ms: int
    vector_ms: int = 0
    graph_ms: int = 0
    vector_hits: list[KnowledgeSearchMatchOut] = Field(default_factory=list)
    graph_hits: list[KnowledgeGraphMatchOut] = Field(default_factory=list)
    memory_hydrated: bool = False
    llm_provider: str
    llm_model: str
    latency_ms: int
    tools_used: list[ToolExecutionTraceOut] = Field(default_factory=list)


class SandboxSessionRequest(BaseModel):
    agent_id: uuid.UUID
    lead_id: uuid.UUID | None = None
    participant_name: str = Field(default="Browser Tester", min_length=1, max_length=100)
    language_override: str | None = Field(default=None, max_length=32)
    initial_message: str | None = Field(default=None, max_length=2000)


class SandboxSessionOut(BaseModel):
    call_session_id: uuid.UUID
    room_name: str
    livekit_url: str
    participant_token: str
    agent_id: uuid.UUID
    agent_version_id: uuid.UUID
    agent_name: str
    version_number: int


class TranscriptSegmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    call_session_id: uuid.UUID
    sequence_num: int
    speaker: str
    text: str
    is_final: bool
    was_interrupted: bool
    confidence: float | None
    timestamp_ms: int
    created_at: datetime


class CallOutcomeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    outcome_type: str
    sentiment: str | None
    objections_json: list[str]
    summary: str | None
    next_step: str | None
    follow_up_date: datetime | None
    qa_score: int | None = None
    qa_rubric_json: dict[str, Any] | None = None
    qa_evaluated_at: datetime | None = None


class CallQualificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    is_qualified: bool
    score: int
    answers_json: dict[str, Any]


class CallUsageMetricOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    stt_provider: str | None
    stt_seconds: float
    llm_provider: str | None
    llm_model: str | None
    llm_input_tokens: int
    llm_output_tokens: int
    tts_provider: str | None
    tts_characters: int
    sip_minutes: float
    p50_turn_latency_ms: int | None
    p95_turn_latency_ms: int | None
    measured_cost_usd: float | None
    cost_is_estimated: bool


class CallSessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    campaign_id: uuid.UUID | None
    agent_id: uuid.UUID
    agent_version_id: uuid.UUID
    lead_id: uuid.UUID | None
    direction: str
    livekit_room_name: str
    sip_call_id: str | None
    twilio_call_sid: str | None
    from_number: str | None
    to_number: str | None
    language_detected: str | None
    current_stage: str
    status: str
    termination_reason: str | None
    started_at: datetime
    answered_at: datetime | None
    ended_at: datetime | None
    duration_seconds: int


class ToolExecutionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    call_session_id: uuid.UUID
    tool_name: str
    provider_type: str
    idempotency_key: str
    arguments_json: dict[str, Any]
    result_json: dict[str, Any]
    status: str
    latency_ms: int
    executed_at: datetime


class CallRecordingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    call_session_id: uuid.UUID
    egress_id: str | None
    storage_bucket: str
    storage_key: str
    format: str
    duration_seconds: int
    size_bytes: int
    is_encrypted: bool | None
    retention_until: datetime | None
    playback_url: str | None = None


class CallAppointmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    call_session_id: uuid.UUID
    attendee_name: str
    attendee_email: str | None
    attendee_phone: str | None
    scheduled_start: datetime
    scheduled_end: datetime
    timezone: str
    meeting_title: str
    meeting_url: str | None
    calendar_provider: str
    status: str
    notes: str | None
    created_at: datetime


class CallAppointmentUpdate(BaseModel):
    status: Literal["confirmed", "completed", "cancelled", "rescheduled"] | None = None
    scheduled_start: datetime | None = None
    scheduled_end: datetime | None = None
    notes: str | None = Field(default=None, max_length=2000)


class CallSessionDetailOut(CallSessionOut):
    transcripts: list[TranscriptSegmentOut] = Field(default_factory=list)
    outcome: CallOutcomeOut | None = None
    qualification: CallQualificationOut | None = None
    usage: CallUsageMetricOut | None = None
    recording: CallRecordingOut | None = None
    tool_executions: list[ToolExecutionOut] = Field(default_factory=list)
    appointments: list[CallAppointmentOut] = Field(default_factory=list)


class WhisperRequest(BaseModel):
    guidance: str = Field(
        min_length=1,
        max_length=1000,
        description="Guidance to inject into the live voice agent context",
    )


class SupervisorActionOut(BaseModel):
    success: bool
    action: str
    call_id: uuid.UUID
    message: str
