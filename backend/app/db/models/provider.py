from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, JSONType, TimestampMixin, UUIDPrimaryKeyMixin


class ProviderConfiguration(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Encrypted organization-level configuration for STT, TTS, LLM, Realtime, and MCP/CRM."""

    __tablename__ = "provider_configurations"
    __table_args__ = (
        Index("ix_provider_org_category", "organization_id", "category"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    # stt | tts | llm | realtime | mcp | crm
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_key: Mapped[str] = mapped_column(String(64), nullable=False)
    encrypted_credentials: Mapped[str] = mapped_column(Text, nullable=False)
    credentials_hint_json: Mapped[dict[str, str]] = mapped_column(
        JSONType, default=dict, nullable=False
    )
    config_json: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class TelephonyTrunk(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Twilio Elastic SIP or BYOC SIP trunk configuration per organization."""

    __tablename__ = "telephony_trunks"
    __table_args__ = (
        Index("ix_trunks_org_active", "organization_id", "is_active"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    carrier: Mapped[str] = mapped_column(String(32), default="twilio", nullable=False)
    direction: Mapped[str] = mapped_column(String(16), default="both", nullable=False)
    sip_domain: Mapped[str] = mapped_column(String(255), nullable=False)
    livekit_trunk_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    caller_id: Mapped[str] = mapped_column(String(32), nullable=False)
    caller_id_series: Mapped[str] = mapped_column(String(24), default="standard", nullable=False)
    cps_limit: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    max_concurrent_calls: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    encrypted_auth_json: Mapped[str] = mapped_column(Text, nullable=False)
    auth_hint_json: Mapped[dict[str, str]] = mapped_column(
        JSONType, default=dict, nullable=False
    )
    config_json: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
