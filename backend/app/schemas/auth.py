from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

UserRole = Literal["owner", "admin", "operator", "viewer"]


class OrganizationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str
    plan_tier: str
    dlt_entity_id: str | None
    default_timezone: str
    data_retention_days: int
    is_active: bool
    created_at: datetime


class OrganizationUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    dlt_entity_id: str | None = Field(default=None, max_length=100)
    default_timezone: str | None = Field(default=None, max_length=64)
    data_retention_days: int | None = Field(default=None, ge=1, le=3650)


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
