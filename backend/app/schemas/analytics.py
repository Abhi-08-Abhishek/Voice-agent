from __future__ import annotations

import uuid

from pydantic import BaseModel, Field


class OutcomeCountItem(BaseModel):
    outcome_type: str
    count: int


class AnalyticsOverviewOut(BaseModel):
    # Measured call & CRM facts
    total_calls: int
    active_calls: int
    completed_calls: int
    failed_calls: int
    no_answer_calls: int
    busy_calls: int
    transferred_calls: int
    qualified_calls: int
    qualification_rate: float
    opted_out_calls: int
    avg_duration_seconds: float
    # Measured telemetry sums
    usage_records_count: int
    measured_total_stt_seconds: float
    measured_total_llm_input_tokens: int
    measured_total_llm_output_tokens: int
    measured_total_tts_characters: int
    measured_total_sip_minutes: float
    avg_p50_turn_latency_ms: float | None = None
    avg_p95_turn_latency_ms: float | None = None
    # Strict cost separation: provider-reported actual vs rate-card estimated
    actual_measured_cost_usd: float
    estimated_cost_usd: float
    combined_cost_usd: float
    # Operational counts
    active_campaigns: int
    total_campaigns: int
    total_leads: int
    suppressed_numbers: int
    outcomes: list[OutcomeCountItem] = Field(default_factory=list)


class CampaignAnalyticsItem(BaseModel):
    campaign_id: uuid.UUID
    campaign_name: str
    status: str
    campaign_type: str
    total_enrolled: int
    completed_leads: int
    dialing_leads: int
    retry_scheduled_leads: int
    failed_leads: int
    opted_out_leads: int
    voicemail_amd_leads: int
    total_calls: int
    qualified_calls: int
    avg_duration_seconds: float
    actual_measured_cost_usd: float
    estimated_cost_usd: float


class AnalyticsCampaignsOut(BaseModel):
    items: list[CampaignAnalyticsItem] = Field(default_factory=list)


class AgentAnalyticsItem(BaseModel):
    agent_id: uuid.UUID
    agent_name: str
    engine_mode: str
    total_calls: int
    completed_calls: int
    qualified_calls: int
    qualification_rate: float
    avg_duration_seconds: float
    avg_p50_turn_latency_ms: float | None = None
    avg_p95_turn_latency_ms: float | None = None
    actual_measured_cost_usd: float
    estimated_cost_usd: float


class AnalyticsAgentsOut(BaseModel):
    items: list[AgentAnalyticsItem] = Field(default_factory=list)


class ProviderAnalyticsItem(BaseModel):
    provider_role: str  # stt | llm | tts | sip
    provider_key: str
    model_name: str | None = None
    call_count: int
    measured_stt_seconds: float = 0.0
    measured_llm_input_tokens: int = 0
    measured_llm_output_tokens: int = 0
    measured_tts_characters: int = 0
    measured_sip_minutes: float = 0.0
    actual_measured_cost_usd: float = 0.0
    estimated_cost_usd: float = 0.0


class AnalyticsProvidersOut(BaseModel):
    items: list[ProviderAnalyticsItem] = Field(default_factory=list)
