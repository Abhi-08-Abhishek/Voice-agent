from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import Boolean, Date, Float, ForeignKey, Index, Integer, String, Text, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import (
    Base,
    EmbeddingVectorType,
    JSONType,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)


class LeadMemoryProfile(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Tier 1: Stable caller preferences, constraints, and identity facts."""

    __tablename__ = "lead_memory_profiles"
    __table_args__ = (
        Index("ix_mem_profile_org_lead", "organization_id", "lead_id"),
        Index("ix_mem_profile_org_phone", "organization_id", "phone_e164"),
        Index("ix_mem_profile_unique_key", "organization_id", "lead_id", "key", unique=True),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    lead_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    phone_e164: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    key: Mapped[str] = mapped_column(String(100), nullable=False)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(
        String(50), default="preference", nullable=False
    )  # preference, constraint, identity, qualification
    confidence: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)


class LeadMemorySemantic(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Tier 2: Long-term conversation facts with vector embeddings."""

    __tablename__ = "lead_memory_semantics"
    __table_args__ = (
        Index("ix_mem_semantic_org_lead", "organization_id", "lead_id"),
        Index("ix_mem_semantic_org_phone", "organization_id", "phone_e164"),
        Index(
            "ix_mem_semantic_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
            postgresql_where=text("embedding IS NOT NULL AND is_active = true"),
        ).ddl_if(dialect="postgresql"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    lead_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    phone_e164: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    embedding: Mapped[list[float] | None] = mapped_column(EmbeddingVectorType, nullable=True)
    category: Mapped[str] = mapped_column(
        String(50), default="fact", nullable=False
    )  # fact, objection, requirement, decision
    confidence: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    source_call_session_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("call_sessions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class LeadMemoryEpisodic(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Tier 3: Historical call interaction logs, conversation summaries, and commitments made."""

    __tablename__ = "lead_memory_episodics"
    __table_args__ = (
        Index("ix_mem_episodic_org_lead", "organization_id", "lead_id"),
        Index("ix_mem_episodic_org_phone", "organization_id", "phone_e164"),
        Index("ix_mem_episodic_date", "organization_id", "episode_date"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    lead_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    phone_e164: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    call_session_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("call_sessions.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    episode_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    call_duration_seconds: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    customer_sentiment: Mapped[str] = mapped_column(String(32), default="neutral", nullable=False)
    commitments_made: Mapped[str | None] = mapped_column(Text, nullable=True)
    objections_logged: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    next_action: Mapped[str | None] = mapped_column(Text, nullable=True)


class LeadMemoryDeal(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Tier 4: Deal posture, qualification progress, blockers, and pipeline status."""

    __tablename__ = "lead_memory_deals"
    __table_args__ = (Index("ix_mem_deal_org_lead", "organization_id", "lead_id"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    lead_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    deal_name: Mapped[str] = mapped_column(
        String(120), default="Primary Sales Opportunity", nullable=False
    )
    stage: Mapped[str] = mapped_column(
        String(50), default="discovery", nullable=False
    )  # discovery, qualified, demo_scheduled, negotiation, closed_won, lost
    goals: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    blockers: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    competitors_mentioned: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
