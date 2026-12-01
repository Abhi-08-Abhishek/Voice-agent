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
from sqlalchemy.orm import Mapped, mapped_column, relationship

from agent_core.constants import (
    DEFAULT_CALL_TIMEOUT_SECONDS,
    DEFAULT_CHAT_MODELS,
    DEFAULT_MAX_DURATION_SECONDS,
    DEFAULT_STT_MODELS,
    DEFAULT_TTS_MODELS,
)
from app.db.base import Base, JSONType, TimestampMixin, UUIDPrimaryKeyMixin


class Agent(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Database-driven AI Voice Agent definition."""

    __tablename__ = "agents"
    __table_args__ = (
        Index("ix_agents_org_slug", "organization_id", "slug", unique=True),
        Index("ix_agents_org_status", "organization_id", "status"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    slug: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)
    active_version_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey(
            "agent_versions.id",
            name="fk_agents_active_version_id",
            ondelete="SET NULL",
            use_alter=True,
        ),
        nullable=True,
    )
    widget_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    widget_key: Mapped[str | None] = mapped_column(
        String(64), nullable=True, unique=True, index=True
    )
    widget_config_json: Mapped[dict[str, Any]] = mapped_column(
        JSONType, default=dict, nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    versions: Mapped[list[AgentVersion]] = relationship(
        back_populates="agent",
        foreign_keys="AgentVersion.agent_id",
        order_by="AgentVersion.version_number.desc()",
        cascade="all, delete-orphan",
    )
    active_version: Mapped[AgentVersion | None] = relationship(
        foreign_keys=[active_version_id],
        post_update=True,
    )


class AgentVersion(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Immutable snapshot of an AI Voice Agent's configuration."""

    __tablename__ = "agent_versions"
    __table_args__ = (
        Index("ix_agent_versions_agent_ver", "agent_id", "version_number", unique=True),
    )

    agent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("agents.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    engine_mode: Mapped[str] = mapped_column(
        String(32), default="cascaded", nullable=False
    )  # cascaded | realtime_multimodal

    # Instructions & Persona
    system_instructions: Mapped[str] = mapped_column(Text, nullable=False)
    sales_objective: Mapped[str] = mapped_column(Text, nullable=False)
    greeting_message: Mapped[str] = mapped_column(Text, nullable=False)
    conversation_rules_json: Mapped[list[str]] = mapped_column(
        JSONType, default=list, nullable=False
    )
    supported_languages: Mapped[list[str]] = mapped_column(
        JSONType, default=lambda: ["en", "hi", "hinglish"], nullable=False
    )

    # Voice / AI Model Configuration
    stt_provider_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("provider_configurations.id", ondelete="SET NULL"),
        nullable=True,
    )
    stt_provider_key: Mapped[str] = mapped_column(String(64), default="sarvam", nullable=False)
    stt_model: Mapped[str] = mapped_column(
        String(120), default=DEFAULT_STT_MODELS["sarvam"], nullable=False
    )

    tts_provider_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("provider_configurations.id", ondelete="SET NULL"),
        nullable=True,
    )
    tts_provider_key: Mapped[str] = mapped_column(String(64), default="cartesia", nullable=False)
    tts_model: Mapped[str] = mapped_column(
        String(120), default=DEFAULT_TTS_MODELS["cartesia"], nullable=False
    )
    voice_id: Mapped[str] = mapped_column(String(160), default="default", nullable=False)
    speaking_speed: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)

    llm_provider_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("provider_configurations.id", ondelete="SET NULL"),
        nullable=True,
    )
    llm_provider_key: Mapped[str] = mapped_column(String(64), default="openai", nullable=False)
    llm_model: Mapped[str] = mapped_column(
        String(120), default=DEFAULT_CHAT_MODELS["openai"], nullable=False
    )
    temperature: Mapped[float] = mapped_column(Float, default=0.4, nullable=False)

    # Sales Workflow, Qualification & Safety
    workflow_stages_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONType, default=list, nullable=False
    )
    qualification_schema_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONType, default=list, nullable=False
    )
    handoff_rules_json: Mapped[dict[str, Any]] = mapped_column(
        JSONType, default=dict, nullable=False
    )
    call_timeout_seconds: Mapped[int] = mapped_column(
        Integer, default=DEFAULT_CALL_TIMEOUT_SECONDS, nullable=False
    )
    max_duration_seconds: Mapped[int] = mapped_column(
        Integer, default=DEFAULT_MAX_DURATION_SECONDS, nullable=False
    )
    fallback_behavior_json: Mapped[dict[str, Any]] = mapped_column(
        JSONType, default=dict, nullable=False
    )
    is_published: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    agent: Mapped[Agent] = relationship(
        back_populates="versions",
        foreign_keys=[agent_id],
    )


class AgentKnowledgeSource(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Links an agent to authorized knowledge base sources."""

    __tablename__ = "agent_knowledge_sources"
    __table_args__ = (Index("ix_agent_kb_unique", "agent_id", "knowledge_source_id", unique=True),)

    agent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("agents.id", ondelete="CASCADE"),
        nullable=False,
    )
    knowledge_source_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("knowledge_sources.id", ondelete="CASCADE"),
        nullable=False,
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    top_k: Mapped[int] = mapped_column(Integer, default=4, nullable=False)
    min_score: Mapped[float] = mapped_column(Float, default=0.35, nullable=False)


class AgentToolPermission(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Per-agent tool & MCP authorization policy."""

    __tablename__ = "agent_tool_permissions"
    __table_args__ = (
        Index("ix_agent_tool_unique", "agent_id", "provider_config_id", "tool_name", unique=True),
    )

    agent_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("agents.id", ondelete="CASCADE"),
        nullable=False,
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    provider_config_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("provider_configurations.id", ondelete="CASCADE"),
        nullable=True,
    )
    tool_name: Mapped[str] = mapped_column(String(120), nullable=False)
    approval_policy: Mapped[str] = mapped_column(
        String(32), default="auto", nullable=False
    )  # auto | confirm_verbal | require_human | disabled
    allowed_args_schema_json: Mapped[dict[str, Any]] = mapped_column(
        JSONType, default=dict, nullable=False
    )
    timeout_ms: Mapped[int] = mapped_column(Integer, default=5000, nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
