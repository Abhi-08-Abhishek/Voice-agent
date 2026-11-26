from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_roles
from app.core.config import Settings, get_settings
from app.db.models.identity import User
from app.db.session import get_db_session
from app.schemas.call import SandboxSessionOut, SandboxSessionRequest
from app.services.sandbox_service import SandboxService

router = APIRouter(prefix="/sandbox", tags=["WebRTC Sandbox"])


@router.post("/session", response_model=SandboxSessionOut, status_code=status.HTTP_201_CREATED)
async def create_sandbox_session(
    payload: SandboxSessionRequest,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> SandboxSessionOut:
    """Create a sandbox CallSession and issue a LiveKit WebRTC test token."""
    service = SandboxService(session, settings)
    return await service.create_session(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        payload=payload,
    )
