from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.schemas.common import TimezoneName

UserRole = Literal["owner", "admin", "operator", "viewer"]


class OrganizationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str
    plan_tier: str
    dlt_entity_id: str | None
    default_timezone: str
    compliance_settings_json: dict[str, Any]
    data_retention_days: int
    is_active: bool
    created_at: datetime


class OrganizationUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    dlt_entity_id: str | None = Field(default=None, max_length=100)
    default_timezone: TimezoneName | None = Field(default=None, max_length=64)
    compliance_settings_json: dict[str, Any] | None = None
    data_retention_days: int | None = Field(default=None, ge=1, le=3650)

    @field_validator("compliance_settings_json")
    @classmethod
    def validate_calling_hours(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value and "calling_hours" in value:
            from app.schemas.common import CallingHoursConfig

            CallingHoursConfig.model_validate(value["calling_hours"])
        return value


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    email: EmailStr
    full_name: str
    clerk_user_id: str | None = None
    role: str
    is_active: bool
    last_login_at: datetime | None
    created_at: datetime


class AuthMeResponse(BaseModel):
    user: UserOut
    organization: OrganizationOut
