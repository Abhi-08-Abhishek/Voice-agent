from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.common import CallingHours
from app.schemas.lead import E164_REGEX, CallComplianceType


class OutboundCallRequest(BaseModel):
    agent_id: uuid.UUID
    telephony_trunk_id: uuid.UUID | None = None
    lead_id: uuid.UUID | None = None
    to_number: str | None = Field(default=None, pattern=E164_REGEX)
    call_type: CallComplianceType = "promotional_140"
    language_override: str | None = Field(default=None, max_length=32)
    calling_hours_json: CallingHours = Field(default_factory=dict)
    bypass_calling_hours: bool = False
    record_call: bool = True


class OutboundCallOut(BaseModel):
    call_session_id: uuid.UUID
    room_name: str
    sip_call_id: str | None
    from_number: str
    to_number: str
    telephony_trunk_id: uuid.UUID
    agent_id: uuid.UUID
    agent_version_id: uuid.UUID
    status: str
    recording_egress_id: str | None = None


class CallTransferRequest(BaseModel):
    mode: Literal["cold_sip", "warm_operator"] = "cold_sip"
    target_phone_or_sip_uri: str | None = Field(default=None, max_length=255)
    reason: str = Field(default="Operator requested handoff", max_length=255)
    play_dialtone: bool = True


class CallTransferOut(BaseModel):
    call_session_id: uuid.UUID
    mode: str
    status: str
    current_stage: str
    room_name: str
    transfer_target: str | None = None
    operator_token: str | None = None
    livekit_url: str | None = None


class TrunkSyncOut(BaseModel):
    telephony_trunk_id: uuid.UUID
    livekit_outbound_trunk_id: str | None = None
    livekit_inbound_trunk_id: str | None = None
    livekit_dispatch_rule_id: str | None = None
    inbound_agent_id: uuid.UUID | None = None
    synced: bool
    message: str


class DetectNumberRequest(BaseModel):
    carrier: str = "twilio"
    account_sid: str
    auth_token: str


class DetectNumberOut(BaseModel):
    phone_number: str | None
    detected: bool
    message: str
