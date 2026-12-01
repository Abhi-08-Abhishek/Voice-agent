from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ComposioKeyRequest(BaseModel):
    api_key: str = Field(
        min_length=10, max_length=500, description="Composio API key from composio.dev"
    )


class ComposioStatusOut(BaseModel):
    is_configured: bool
    masked_key: str | None = None
    connected_accounts: list[dict[str, Any]] = Field(default_factory=list)
    error: str | None = None


class ComposioConnectOut(BaseModel):
    app_name: str
    redirect_url: str | None = None
    connected_account_id: str | None = None
    connection_status: str | None = None
