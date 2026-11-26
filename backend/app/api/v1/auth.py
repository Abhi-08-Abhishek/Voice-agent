from __future__ import annotations

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_roles
from app.core.config import Settings, get_settings
from app.core.exceptions import BadRequestError
from app.db.models.identity import User
from app.db.session import get_db_session
from app.schemas.auth import (
    AuthMeResponse,
    OrganizationOut,
    OrganizationUpdateRequest,
)
from app.services.auth_service import AuthService

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/register", status_code=status.HTTP_400_BAD_REQUEST)
async def register() -> None:
    """Legacy registration endpoint disabled; authentication is managed via Clerk."""
    raise BadRequestError("Legacy registration is disabled. Please create an account via Clerk.")


@router.post("/login", status_code=status.HTTP_400_BAD_REQUEST)
async def login() -> None:
    """Legacy password login endpoint disabled; authentication is managed via Clerk."""
    raise BadRequestError("Legacy password login is disabled. Please sign in via Clerk.")


@router.post("/refresh", status_code=status.HTTP_400_BAD_REQUEST)
async def refresh_token() -> None:
    """Legacy refresh endpoint disabled; authentication is managed via Clerk."""
    raise BadRequestError("Legacy token refresh is disabled. Clerk automatically refreshes sessions.")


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
