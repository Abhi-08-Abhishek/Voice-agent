from __future__ import annotations

from typing import Any
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_roles
from app.core.config import Settings, get_settings
from app.db.models.identity import User
from app.db.session import get_db_session
from app.schemas.integrations import (
    ComposioConnectOut,
    ComposioKeyRequest,
    ComposioStatusOut,
)
from app.services.composio_service import ComposioService

router = APIRouter(prefix="/integrations", tags=["Integrations & Composio"])


@router.post("/composio/key", response_model=dict[str, Any])
async def save_composio_key(
    payload: ComposioKeyRequest,
    current_user: User = Depends(require_roles("owner", "admin")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Save and verify the workspace Composio API key with Fernet encryption."""
    service = ComposioService(session, settings)
    return await service.save_api_key(
        organization_id=current_user.organization_id,
        api_key=payload.api_key,
    )


@router.get("/composio/status", response_model=ComposioStatusOut)
async def get_composio_status(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> ComposioStatusOut:
    """Retrieve Composio configuration status and list of connected accounts."""
    service = ComposioService(session, settings)
    res = await service.get_status(organization_id=current_user.organization_id)
    return ComposioStatusOut(**res)


@router.post("/composio/connect/{app_name}", response_model=ComposioConnectOut)
async def initiate_composio_connection(
    app_name: str,
    redirect_url: str | None = Query(default=None),
    current_user: User = Depends(require_roles("owner", "admin")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> ComposioConnectOut:
    """Generate a one-click OAuth authorization link for Google Calendar, Drive, Sheets, etc."""
    service = ComposioService(session, settings)
    res = await service.initiate_connection(
        organization_id=current_user.organization_id,
        app_name=app_name,
        redirect_url=redirect_url,
    )
    return ComposioConnectOut(**res)
