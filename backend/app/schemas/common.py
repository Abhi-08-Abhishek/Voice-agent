from __future__ import annotations

from pydantic import BaseModel, Field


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
