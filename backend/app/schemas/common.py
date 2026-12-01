from __future__ import annotations

from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, Field

from agent_core.dates import validate_timezone


class PaginationMeta(BaseModel):
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=100)
    total: int = Field(ge=0)
    total_pages: int = Field(ge=0)


class PaginatedResponse[T](BaseModel):
    items: list[T]
    meta: PaginationMeta


class HealthResponse(BaseModel):
    status: str
    environment: str
    database: str


class MessageResponse(BaseModel):
    message: str


TimezoneName = Annotated[str, AfterValidator(validate_timezone)]


class CallingHoursConfig(BaseModel):
    model_config = {"extra": "forbid"}
    start: str = Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    end: str = Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    allowed_weekdays: list[Annotated[int, Field(ge=0, le=6)]] | None = None


def validate_calling_hours(value: dict[str, Any]) -> dict[str, Any]:
    if not value:
        return {}
    return CallingHoursConfig.model_validate(value).model_dump(exclude_none=True)


CallingHours = Annotated[dict[str, Any], AfterValidator(validate_calling_hours)]
