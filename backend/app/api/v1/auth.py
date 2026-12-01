from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_roles
from app.core.config import Settings, get_settings
from app.db.models.identity import User
from app.db.session import get_db_session
from app.schemas.auth import (
    AuthMeResponse,
    OrganizationOut,
    OrganizationUpdateRequest,
)
from app.services.auth_service import AuthService

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.get("/me", response_model=AuthMeResponse)
async def me(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> AuthMeResponse:
    """Return the authenticated user and organization details."""
    service = AuthService(session, settings)
    return await service.get_me(current_user)


@router.patch("/organization", response_model=OrganizationOut)
async def update_organization(
    payload: OrganizationUpdateRequest,
    current_user: User = Depends(require_roles("owner", "admin")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> OrganizationOut:
    """Update organization settings (DLT ID, timezone, retention policy)."""
    service = AuthService(session, settings)
    return await service.update_organization(
        current_user.organization_id,
        payload,
        actor_user_id=current_user.id,
    )
