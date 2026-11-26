from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

EngineMode = Literal["cascaded", "realtime_multimodal"]
AgentStatus = Literal["draft", "active", "paused", "archived"]

DEFAULT_WORKFLOW_STAGES = [
    {"stage": "INTRODUCTION", "goal": "Greet caller, disclose AI identity, confirm availability"},
    {"stage": "DISCOVERY", "goal": "Understand customer requirements and pain points"},
    {"stage": "QUALIFICATION", "goal": "Ask configured qualification questions naturally"},
    {"stage": "PRODUCT_DISCUSSION", "goal": "Explain relevant product fit using Knowledge Base"},
    {"stage": "OBJECTION_HANDLING", "goal": "Address questions or concerns empathetically"},
    {"stage": "INTEREST_CONFIRMATION", "goal": "Confirm buying intent or next step"},
    {"stage": "APPOINTMENT", "goal": "Schedule callback or demo via MCP calendar/CRM tools"},
    {"stage": "CLOSING", "goal": "Confirm details and close politely"},
]


class WorkflowStageConfig(BaseModel):
    stage: str = Field(min_length=2, max_length=64)
    goal: str = Field(min_length=2, max_length=500)
    required: bool = False


class QualificationFieldConfig(BaseModel):
    key: str = Field(min_length=1, max_length=64)
    question: str = Field(min_length=3, max_length=500)
    required: bool = True
    field_type: Literal["text", "boolean", "number", "enum"] = "text"
    options: list[str] = Field(default_factory=list)


class AgentVersionConfig(BaseModel):
    engine_mode: EngineMode = "cascaded"
    system_instructions: str = Field(min_length=10)
    sales_objective: str = Field(min_length=5)
    greeting_message: str = Field(min_length=3)
    conversation_rules_json: list[str] = Field(default_factory=list)
    supported_languages: list[str] = Field(default_factory=lambda: ["en", "hi", "hinglish"])

    stt_provider_id: uuid.UUID | None = None
    stt_provider_key: str = Field(default="sarvam", min_length=2, max_length=64)
    stt_model: str = Field(default="saaras:v4", min_length=2, max_length=120)

    tts_provider_id: uuid.UUID | None = None
    tts_provider_key: str = Field(default="cartesia", min_length=2, max_length=64)
    tts_model: str = Field(default="sonic-2", min_length=2, max_length=120)
    voice_id: str = Field(default="default", min_length=1, max_length=160)
    speaking_speed: float = Field(default=1.0, ge=0.5, le=2.0)

    llm_provider_id: uuid.UUID | None = None
    llm_provider_key: str = Field(default="openai", min_length=2, max_length=64)
    llm_model: str = Field(default="gpt-4o-mini", min_length=2, max_length=120)
    temperature: float = Field(default=0.4, ge=0.0, le=1.5)

    workflow_stages_json: list[WorkflowStageConfig] = Field(
        default_factory=lambda: [WorkflowStageConfig(**item) for item in DEFAULT_WORKFLOW_STAGES]
    )
    qualification_schema_json: list[QualificationFieldConfig] = Field(default_factory=list)
    handoff_rules_json: dict[str, Any] = Field(default_factory=dict)
    call_timeout_seconds: int = Field(default=30, ge=5, le=120)
    max_duration_seconds: int = Field(default=900, ge=60, le=3600)
    fallback_behavior_json: dict[str, Any] = Field(default_factory=dict)

    @field_validator("supported_languages")
    @classmethod
    def _validate_languages(cls, langs: list[str]) -> list[str]:
        if not langs:
            raise ValueError("At least one supported language is required")
        normalized = [lang.strip().lower() for lang in langs if lang.strip()]
        if not normalized:
            raise ValueError("Supported languages cannot be empty")
        return list(dict.fromkeys(normalized))


class AgentCreate(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=2000)
    status: AgentStatus = "draft"
    config: AgentVersionConfig


class AgentUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=2000)
    status: AgentStatus | None = None
    config: AgentVersionConfig | None = None


class AgentVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    agent_id: uuid.UUID
    organization_id: uuid.UUID
    version_number: int
    engine_mode: str
    system_instructions: str
    sales_objective: str
    greeting_message: str
    conversation_rules_json: list[str]
    supported_languages: list[str]
    stt_provider_id: uuid.UUID | None
    stt_provider_key: str
    stt_model: str
    tts_provider_id: uuid.UUID | None
    tts_provider_key: str
    tts_model: str
    voice_id: str
    speaking_speed: float
    llm_provider_id: uuid.UUID | None
    llm_provider_key: str
    llm_model: str
    temperature: float
    workflow_stages_json: list[dict[str, Any]]
    qualification_schema_json: list[dict[str, Any]]
    handoff_rules_json: dict[str, Any]
    call_timeout_seconds: int
    max_duration_seconds: int
    fallback_behavior_json: dict[str, Any]
    is_published: bool
    created_at: datetime


class AgentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    name: str
    slug: str
    description: str | None
    status: str
    active_version_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class AgentDetailOut(AgentOut):
    active_version: AgentVersionOut | None = None
