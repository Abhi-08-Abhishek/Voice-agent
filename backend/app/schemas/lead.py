from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.schemas.common import CallingHours, TimezoneName

E164_REGEX = r"^\+[1-9][0-9]{6,14}$"
SuppressionReason = Literal[
    "user_voice_opt_out",
    "dtmf_opt_out",
    "trai_dnd",
    "manual",
    "bounced",
]
CallComplianceType = Literal["promotional_140", "transactional_160", "internal_test"]


class LeadCreate(BaseModel):
    full_name: str = Field(min_length=1, max_length=200)
    phone_e164: str = Field(pattern=E164_REGEX)
    email: EmailStr | None = None
    company: str | None = Field(default=None, max_length=200)
    preferred_language: str = Field(default="en", max_length=32)
    timezone: TimezoneName | None = Field(default=None, max_length=64)
    status: str = Field(default="new", max_length=64)
    external_crm_id: str | None = Field(default=None, max_length=160)
    custom_fields_json: dict[str, Any] = Field(default_factory=dict)
    notes: str | None = None
    assigned_agent_id: uuid.UUID | None = None
    grant_consent: bool = False
    consent_source: str = Field(default="manual_dashboard", max_length=120)
    consent_proof_reference: str | None = Field(default=None, max_length=255)


class LeadUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=200)
    phone_e164: str | None = Field(default=None, pattern=E164_REGEX)
    email: EmailStr | None = None
    company: str | None = Field(default=None, max_length=200)
    preferred_language: str | None = Field(default=None, max_length=32)
    timezone: TimezoneName | None = Field(default=None, max_length=64)
    status: str | None = Field(default=None, max_length=64)
    custom_fields_json: dict[str, Any] | None = None
    notes: str | None = None
    assigned_agent_id: uuid.UUID | None = None


class LeadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    assigned_agent_id: uuid.UUID | None = None
    external_crm_id: str | None
    full_name: str
    phone_e164: str
    email: str | None
    company: str | None
    preferred_language: str
    timezone: str
    status: str
    custom_fields_json: dict[str, Any]
    notes: str | None
    created_at: datetime
    updated_at: datetime


class ConsentCreate(BaseModel):
    channel: str = Field(default="voice", max_length=32)
    consent_type: str = Field(default="outbound_sales", max_length=64)
    granted: bool = True
    source: str = Field(min_length=2, max_length=120)
    proof_reference: str | None = Field(default=None, max_length=255)
    expires_at: datetime | None = None


class ConsentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    lead_id: uuid.UUID | None
    phone_e164: str
    channel: str
    consent_type: str
    granted: bool
    source: str
    proof_reference: str | None
    recorded_at: datetime
    expires_at: datetime | None


class LeadOptOutRequest(BaseModel):
    reason: SuppressionReason = "manual"
    source_call_id: uuid.UUID | None = None


class SuppressionCreate(BaseModel):
    phone_e164: str = Field(pattern=E164_REGEX)
    reason: SuppressionReason = "manual"
    source_call_id: uuid.UUID | None = None


class SuppressionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    phone_e164: str
    reason: str
    source_call_id: uuid.UUID | None
    suppressed_at: datetime


class ComplianceCheckRequest(BaseModel):
    phone_e164: str | None = Field(default=None, pattern=E164_REGEX)
    lead_id: uuid.UUID | None = None
    telephony_trunk_id: uuid.UUID | None = None
    call_type: CallComplianceType = "promotional_140"
    calling_hours_json: CallingHours = Field(default_factory=dict)
    bypass_calling_hours: bool = False


class ComplianceCheckOut(BaseModel):
    allowed: bool
    phone_e164: str
    lead_id: uuid.UUID | None = None
    call_type: str
    reasons: list[str] = Field(default_factory=list)
    is_suppressed: bool
    has_valid_consent: bool
    within_calling_hours: bool
    calling_window_detail: str
    trunk_available: bool


class LeadImportRowError(BaseModel):
    row_number: int
    phone_e164: str | None = None
    error: str


class LeadImportResultOut(BaseModel):
    total_rows: int
    created_count: int
    skipped_count: int
    error_count: int
    created_lead_ids: list[uuid.UUID] = Field(default_factory=list)
    errors: list[LeadImportRowError] = Field(default_factory=list)


class CallbackScheduleCreate(BaseModel):
    scheduled_for: datetime
    timezone: TimezoneName | None = Field(default=None, max_length=64)
    notes: str | None = None
    campaign_id: uuid.UUID | None = None
    source_call_id: uuid.UUID | None = None


class CallbackScheduleUpdate(BaseModel):
    scheduled_for: datetime | None = None
    timezone: TimezoneName | None = Field(default=None, max_length=64)
    notes: str | None = None
    status: Literal["pending", "completed", "cancelled", "missed"] | None = None


class CallbackScheduleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    lead_id: uuid.UUID
    campaign_id: uuid.UUID | None
    source_call_id: uuid.UUID | None
    scheduled_for: datetime
    timezone: str
    notes: str | None
    status: str
    created_at: datetime
    updated_at: datetime


class LeadErasureRequest(BaseModel):
    reason: str = Field(default="dpdp_user_request", min_length=2, max_length=120)
    preserve_suppression_hash: Literal[True] = True


class LeadErasureResultOut(BaseModel):
    lead_id: uuid.UUID
    erased_at: datetime
    anonymized_calls: int
    redacted_transcripts: int
    deleted_recordings: int
    pending_recording_deletions: int = 0
    redacted_consents: int
    cancelled_callbacks: int
    suppressions_processed: int
    audit_log_id: uuid.UUID | None = None


class RetentionSweepResultOut(BaseModel):
    organizations_checked: int
    expired_recordings_deleted: int
    redacted_transcripts: int
    swept_at: datetime
