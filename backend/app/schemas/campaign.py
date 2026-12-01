from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import CallingHours
from app.schemas.lead import CallComplianceType

CampaignStatus = Literal[
    "draft",
    "scheduled",
    "running",
    "paused",
    "completed",
    "archived",
]


class CampaignCreate(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    objective: str = Field(min_length=3, max_length=2000)
    agent_id: uuid.UUID
    telephony_trunk_id: uuid.UUID | None = None
    campaign_type: CallComplianceType = "promotional_140"
    dlt_template_id: str | None = Field(default=None, max_length=120)
    target_language: str = Field(default="hinglish", max_length=32)
    calling_hours_json: CallingHours = Field(default_factory=dict)
    scheduled_start_at: datetime | None = None
    scheduled_end_at: datetime | None = None
    max_attempts: int = Field(default=3, ge=1, le=10)
    retry_interval_minutes: int = Field(default=60, ge=1, le=10080)
    concurrent_call_limit: int = Field(default=5, ge=1, le=500)
    campaign_instructions: str | None = None
    qualification_criteria_json: dict[str, Any] = Field(default_factory=dict)
    follow_up_strategy_json: dict[str, Any] = Field(default_factory=dict)
    lead_ids: list[uuid.UUID] = Field(default_factory=list)

    @field_validator("qualification_criteria_json", "follow_up_strategy_json")
    @classmethod
    def reject_unsupported_rules(cls, value):
        if value:
            raise ValueError(
                "Configure qualification on the agent and schedule follow-ups explicitly"
            )
        return value


class CampaignUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    objective: str | None = Field(default=None, min_length=3, max_length=2000)
    telephony_trunk_id: uuid.UUID | None = None
    campaign_type: CallComplianceType | None = None
    dlt_template_id: str | None = Field(default=None, max_length=120)
    target_language: str | None = Field(default=None, max_length=32)
    calling_hours_json: CallingHours | None = None
    scheduled_start_at: datetime | None = None
    scheduled_end_at: datetime | None = None
    max_attempts: int | None = Field(default=None, ge=1, le=10)
    retry_interval_minutes: int | None = Field(default=None, ge=1, le=10080)
    concurrent_call_limit: int | None = Field(default=None, ge=1, le=500)
    campaign_instructions: str | None = None
    qualification_criteria_json: dict[str, Any] | None = None
    follow_up_strategy_json: dict[str, Any] | None = None

    @field_validator("qualification_criteria_json", "follow_up_strategy_json")
    @classmethod
    def reject_unsupported_rules(cls, value):
        if value:
            raise ValueError(
                "Configure qualification on the agent and schedule follow-ups explicitly"
            )
        return value


class CampaignSummaryStats(BaseModel):
    total_leads: int = 0
    pending: int = 0
    dialing: int = 0
    retry_scheduled: int = 0
    completed: int = 0
    failed: int = 0
    opted_out: int = 0
    skipped_compliance: int = 0
    voicemail_amd: int = 0


class CampaignOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    agent_id: uuid.UUID
    agent_version_id: uuid.UUID
    telephony_trunk_id: uuid.UUID | None
    name: str
    objective: str
    campaign_type: str
    dlt_template_id: str | None
    target_language: str
    status: str
    calling_hours_json: dict[str, Any]
    scheduled_start_at: datetime | None
    scheduled_end_at: datetime | None
    max_attempts: int
    retry_interval_minutes: int
    concurrent_call_limit: int
    campaign_instructions: str | None
    qualification_criteria_json: dict[str, Any]
    follow_up_strategy_json: dict[str, Any]
    created_at: datetime
    updated_at: datetime
    stats: CampaignSummaryStats | None = None


class CampaignEnrollLeadsRequest(BaseModel):
    lead_ids: list[uuid.UUID] = Field(default_factory=list)
    status_filter: str | None = Field(default=None, max_length=64)


class CampaignEnrollResultOut(BaseModel):
    campaign_id: uuid.UUID
    enrolled_count: int
    skipped_existing_count: int


class CampaignLeadOut(BaseModel):
    id: uuid.UUID
    campaign_id: uuid.UUID
    lead_id: uuid.UUID
    lead_name: str
    lead_phone_e164: str
    lead_company: str | None = None
    lead_status: str
    state: str
    attempt_count: int
    next_attempt_at: datetime | None = None
    last_call_id: uuid.UUID | None = None
    last_call_status: str | None = None
    updated_at: datetime


class CampaignDetailOut(CampaignOut):
    stats: CampaignSummaryStats = Field(default_factory=CampaignSummaryStats)
    agent_name: str | None = None
    trunk_name: str | None = None


class CampaignDispatchBatchRequest(BaseModel):
    max_calls: int | None = Field(default=None, ge=1, le=100)
    bypass_calling_hours: bool = False


class CampaignTickResultOut(BaseModel):
    campaign_id: uuid.UUID
    campaign_status: str
    dispatched_count: int
    skipped_compliance_count: int
    deferred_capacity_count: int
    rescheduled_window_count: int
    dispatched_call_ids: list[uuid.UUID] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
