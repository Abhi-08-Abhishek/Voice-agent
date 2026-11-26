from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class MemoryProfileCreate(BaseModel):
    key: str = Field(min_length=1, max_length=100)
    value: str = Field(min_length=1)
    category: str = Field(default="preference", max_length=50)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    lead_id: uuid.UUID | None = None
    phone_e164: str | None = None


class MemoryProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    lead_id: uuid.UUID | None
    phone_e164: str | None
    key: str
    value: str
    category: str
    confidence: float
    created_at: datetime
    updated_at: datetime


class MemorySemanticCreate(BaseModel):
    content: str = Field(min_length=1)
    category: str = Field(default="fact", max_length=50)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    lead_id: uuid.UUID | None = None
    phone_e164: str | None = None
    source_call_session_id: uuid.UUID | None = None


class MemorySemanticOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    lead_id: uuid.UUID | None
    phone_e164: str | None
    content: str
    category: str
    confidence: float
    source_call_session_id: uuid.UUID | None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class MemorySemanticSearchRequest(BaseModel):
    query: str = Field(min_length=1)
    limit: int = Field(default=5, ge=1, le=20)
    category: str | None = None
    lead_id: uuid.UUID | None = None
    phone_e164: str | None = None


class MemorySemanticSearchHit(BaseModel):
    id: str
    content: str
    category: str
    confidence: float
    score: float
    created_at: str | None = None


class MemoryEpisodicCreate(BaseModel):
    call_session_id: uuid.UUID
    episode_date: date
    summary: str
    call_duration_seconds: int = 0
    customer_sentiment: str = "neutral"
    commitments_made: str | None = None
    objections_logged: list[str] = Field(default_factory=list)
    next_action: str | None = None
    lead_id: uuid.UUID | None = None
    phone_e164: str | None = None


class MemoryEpisodicOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    lead_id: uuid.UUID | None
    phone_e164: str | None
    call_session_id: uuid.UUID
    episode_date: date
    call_duration_seconds: int
    summary: str
    customer_sentiment: str
    commitments_made: str | None
    objections_logged: list[str]
    next_action: str | None
    created_at: datetime


class MemoryDealUpdate(BaseModel):
    deal_name: str | None = None
    stage: str | None = None
    goals: list[str] | None = None
    blockers: list[str] | None = None
    competitors_mentioned: list[str] | None = None


class MemoryDealOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    lead_id: uuid.UUID | None
    deal_name: str
    stage: str
    goals: list[str]
    blockers: list[str]
    competitors_mentioned: list[str]
    updated_at: datetime


class CallerMemoryOverviewOut(BaseModel):
    lead_id: uuid.UUID | None = None
    phone_e164: str | None = None
    profiles: list[MemoryProfileOut] = Field(default_factory=list)
    deal: MemoryDealOut | None = None
    recent_episodes: list[MemoryEpisodicOut] = Field(default_factory=list)
    semantic_count: int = 0
    compiled_prompt_context: str = ""


class MemoryConsolidateRequest(BaseModel):
    lead_id: uuid.UUID | None = None
    phone_e164: str | None = None


class MemoryConsolidateResponse(BaseModel):
    success: bool
    episodes_analyzed: int
    new_facts_extracted: int
    extracted_facts: list[str] = Field(default_factory=list)
