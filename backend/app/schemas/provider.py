from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ProviderCategory = Literal["stt", "tts", "llm", "realtime", "mcp", "crm", "composio", "graph"]
TrunkCarrier = Literal["twilio", "telnyx", "plivo", "exotel", "custom_sip"]
TrunkDirection = Literal["inbound", "outbound", "both"]
CallerIdSeries = Literal["standard", "140", "160"]


class ProviderTestOut(BaseModel):
    provider_id: uuid.UUID
    ok: bool
    latency_ms: int | None
    verification: Literal["verified", "failed", "unverified"]
    message: str


class ProviderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=120)
    category: ProviderCategory
    provider_key: str = Field(min_length=2, max_length=64)
    credentials: dict[str, Any] = Field(min_length=1)
    config_json: dict[str, Any] = Field(default_factory=dict)
    is_default: bool = False


class ProviderUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=2, max_length=120)
    credentials: dict[str, Any] | None = Field(default=None, min_length=1)
    config_json: dict[str, Any] | None = None
    is_default: bool | None = None
    is_active: bool | None = None


class ProviderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    name: str
    category: str
    provider_key: str
    credentials_hint_json: dict[str, str]
    config_json: dict[str, Any]
    is_default: bool
    is_active: bool
    created_at: datetime
    updated_at: datetime


class TelephonyTrunkCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=2, max_length=120)
    carrier: TrunkCarrier = "twilio"
    direction: TrunkDirection = "both"
    sip_domain: str = Field(min_length=3, max_length=255)
    livekit_trunk_id: str | None = Field(default=None, max_length=120)
    caller_id: str = Field(min_length=4, max_length=32, pattern=r"^\+?[0-9]{4,20}$")
    caller_id_series: CallerIdSeries = "standard"
    cps_limit: int = Field(default=2, ge=1, le=100)
    max_concurrent_calls: int = Field(default=10, ge=1, le=500)
    auth_credentials: dict[str, Any] = Field(min_length=1)
    config_json: dict[str, Any] = Field(default_factory=dict)


class TelephonyTrunkUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=2, max_length=120)
    direction: TrunkDirection | None = None
    sip_domain: str | None = Field(default=None, min_length=3, max_length=255)
    livekit_trunk_id: str | None = Field(default=None, max_length=120)
    caller_id: str | None = Field(
        default=None, min_length=4, max_length=32, pattern=r"^\+?[0-9]{4,20}$"
    )
    caller_id_series: CallerIdSeries | None = None
    cps_limit: int | None = Field(default=None, ge=1, le=100)
    max_concurrent_calls: int | None = Field(default=None, ge=1, le=500)
    auth_credentials: dict[str, Any] | None = Field(default=None, min_length=1)
    config_json: dict[str, Any] | None = None
    is_active: bool | None = None


class TelephonyTrunkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    name: str
    carrier: str
    direction: str
    sip_domain: str
    livekit_trunk_id: str | None
    caller_id: str
    caller_id_series: str
    cps_limit: int
    max_concurrent_calls: int
    auth_hint_json: dict[str, str]
    config_json: dict[str, Any]
    is_active: bool
    created_at: datetime
    updated_at: datetime
