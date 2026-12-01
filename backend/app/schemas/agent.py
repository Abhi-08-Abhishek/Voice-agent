from __future__ import annotations

import re
import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from agent_core.constants import (
    DEFAULT_CALL_TIMEOUT_SECONDS,
    DEFAULT_CHAT_MODELS,
    DEFAULT_GUARDRAIL_REFUSAL,
    DEFAULT_MAX_DURATION_SECONDS,
    DEFAULT_STT_MODELS,
    DEFAULT_TIMEZONE,
    DEFAULT_TTS_MODELS,
    SalesStage,
)
from agent_core.prompts import DEFAULT_WORKFLOW_STAGES

EngineMode = Literal["cascaded", "realtime_multimodal"]
AgentStatus = Literal["draft", "active", "paused", "archived"]


class WorkflowStageConfig(BaseModel):
    stage: SalesStage
    goal: str = Field(min_length=2, max_length=500)
    required: bool = False


class QualificationFieldConfig(BaseModel):
    key: str = Field(min_length=1, max_length=64)
    question: str = Field(min_length=3, max_length=500)
    required: bool = True
    field_type: Literal["text", "boolean", "number", "enum"] = "text"
    options: list[str] = Field(default_factory=list, validate_default=True)

    @field_validator("options")
    @classmethod
    def validate_options(cls, options: list[str], info) -> list[str]:
        options = list(dict.fromkeys(option.strip() for option in options if option.strip()))
        if info.data.get("field_type") == "enum" and not options:
            raise ValueError("Enum qualification fields require options")
        if info.data.get("field_type") != "enum" and options:
            raise ValueError("Only enum qualification fields accept options")
        return options


class GuardrailSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    max_input_chars: int = Field(default=4000, ge=200, le=20000)
    enabled: bool = True
    block_prompt_injection: bool = True
    sanitize_retrieved_context: bool = True
    output_leak_guard: bool = True
    ai_moderation: bool = False
    blocked_topics: list[str] = Field(default_factory=list, max_length=50)
    safe_refusal_message: str = Field(
        default=DEFAULT_GUARDRAIL_REFUSAL,
        min_length=1,
        max_length=500,
    )


class HandoffRules(BaseModel):
    model_config = ConfigDict(extra="forbid")
    transfer_number: str | None = None

    @field_validator("transfer_number")
    @classmethod
    def validate_target(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        value = value.strip()
        if not re.fullmatch(r"(?:\+[1-9]\d{6,14}|sip:[^\s]+|tel:\+[1-9]\d{6,14})", value):
            raise ValueError("Handoff target must be an E.164 number or SIP URI")
        return value


class ConversationSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    guardrails: GuardrailSettings | None = None
    voicemail_message: str | None = Field(default=None, min_length=1, max_length=2000)


class AgentDefaultsOut(BaseModel):
    stt_provider_key: str = "sarvam"
    stt_model: str = DEFAULT_STT_MODELS["sarvam"]
    tts_provider_key: str = "cartesia"
    tts_model: str = DEFAULT_TTS_MODELS["cartesia"]
    llm_provider_key: str = "openai"
    llm_model: str = DEFAULT_CHAT_MODELS["openai"]
    call_timeout_seconds: int = DEFAULT_CALL_TIMEOUT_SECONDS
    max_duration_seconds: int = DEFAULT_MAX_DURATION_SECONDS
    timezone: str = DEFAULT_TIMEZONE
    workflow_stage_options: list[SalesStage] = Field(default_factory=lambda: list(SalesStage))
    workflow_stages_json: list[WorkflowStageConfig] = Field(
        default_factory=lambda: [WorkflowStageConfig(**item) for item in DEFAULT_WORKFLOW_STAGES]
    )
    guardrails: GuardrailSettings = Field(default_factory=GuardrailSettings)


class AgentVersionConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    engine_mode: EngineMode = "cascaded"
    system_instructions: str = Field(min_length=10)
    sales_objective: str = Field(min_length=5)
    greeting_message: str = Field(min_length=3)
    conversation_rules_json: list[str] = Field(default_factory=list)
    supported_languages: list[str] = Field(default_factory=lambda: ["en", "hi", "hinglish"])

    stt_provider_id: uuid.UUID | None = None
    stt_provider_key: str = Field(default="sarvam", min_length=2, max_length=64)
    stt_model: str = Field(default=DEFAULT_STT_MODELS["sarvam"], min_length=2, max_length=120)

    tts_provider_id: uuid.UUID | None = None
    tts_provider_key: str = Field(default="cartesia", min_length=2, max_length=64)
    tts_model: str = Field(default=DEFAULT_TTS_MODELS["cartesia"], min_length=2, max_length=120)
    voice_id: str = Field(default="default", min_length=1, max_length=160)
    speaking_speed: float = Field(default=1.0, ge=0.5, le=2.0)

    llm_provider_id: uuid.UUID | None = None
    llm_provider_key: str = Field(default="openai", min_length=2, max_length=64)
    llm_model: str = Field(default=DEFAULT_CHAT_MODELS["openai"], min_length=2, max_length=120)
    temperature: float = Field(default=0.4, ge=0.0, le=1.5)

    workflow_stages_json: list[WorkflowStageConfig] = Field(
        default_factory=lambda: [WorkflowStageConfig(**item) for item in DEFAULT_WORKFLOW_STAGES]
    )
    qualification_schema_json: list[QualificationFieldConfig] = Field(default_factory=list)
    handoff_rules_json: dict[str, Any] = Field(default_factory=dict)
    call_timeout_seconds: int = Field(default=DEFAULT_CALL_TIMEOUT_SECONDS, ge=5, le=120)
    max_duration_seconds: int = Field(default=DEFAULT_MAX_DURATION_SECONDS, ge=60, le=3600)
    fallback_behavior_json: dict[str, Any] = Field(default_factory=dict)

    @field_validator("workflow_stages_json", "qualification_schema_json")
    @classmethod
    def validate_unique_fields(cls, items, info):
        attr = "stage" if info.field_name == "workflow_stages_json" else "key"
        if attr == "stage" and (not items or items[0].stage != SalesStage.INTRODUCTION):
            raise ValueError("The workflow must begin with INTRODUCTION")
        values = [getattr(item, attr) for item in items]
        if len(values) != len(set(values)):
            raise ValueError(f"Duplicate {attr} values are not allowed")
        return items

    @field_validator("handoff_rules_json")
    @classmethod
    def validate_handoff(cls, value: dict[str, Any]) -> dict[str, Any]:
        return HandoffRules.model_validate(value).model_dump(exclude_none=True)

    @field_validator("fallback_behavior_json")
    @classmethod
    def validate_conversation_settings(cls, value: dict[str, Any]) -> dict[str, Any]:
        return ConversationSettings.model_validate(value).model_dump(exclude_none=True)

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


WidgetMode = Literal["both", "chat", "voice"]


class AgentWidgetConfig(BaseModel):
    mode: WidgetMode = "both"
    title: str | None = Field(default=None, max_length=120)
    subtitle: str | None = Field(default=None, max_length=240)
    accent_color: str = Field(default="#111827", max_length=32)
    position: Literal["bottom-right", "bottom-left"] = "bottom-right"
    allowed_domains: list[str] = Field(default_factory=lambda: ["*"])
    collect_visitor_info: bool = False

    @field_validator("allowed_domains")
    @classmethod
    def validate_allowed_domains(cls, domains: list[str]) -> list[str]:
        normalized = [domain.strip().lower() for domain in domains]
        if not normalized or any(
            domain != "*" and not re.fullmatch(r"(?:\*\.)?[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", domain)
            for domain in normalized
        ):
            raise ValueError("Use hostnames, optional *. subdomains, or an explicit *")
        return list(dict.fromkeys(normalized))


class AgentWidgetUpdate(BaseModel):
    widget_enabled: bool
    config: AgentWidgetConfig = Field(default_factory=AgentWidgetConfig)


class AgentWidgetOut(BaseModel):
    agent_id: uuid.UUID
    widget_enabled: bool
    widget_key: str | None
    config: AgentWidgetConfig


class AgentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    name: str
    slug: str
    description: str | None
    status: str
    active_version_id: uuid.UUID | None
    widget_enabled: bool = False
    widget_key: str | None = None
    widget_config_json: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class AgentDetailOut(AgentOut):
    active_version: AgentVersionOut | None = None
