from __future__ import annotations

import re
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import NotFoundError, UnauthorizedError
from app.db.models.identity import User
from app.repositories.identity_repo import IdentityRepository
from app.schemas.auth import (
    AuthMeResponse,
    OrganizationOut,
    OrganizationUpdateRequest,
)


def slugify(text: str) -> str:
    """Convert display name into a URL-safe lowercase slug."""
    cleaned = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return cleaned or "workspace"


class AuthService:
    """Organization management and authenticated user context service (powered by Clerk)."""

    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self._session = session
        self._settings = settings
        self._repo = IdentityRepository(session)

    async def get_me(self, user: User) -> AuthMeResponse:
        org = await self._repo.get_organization_by_id(user.organization_id)
        if not org:
            raise UnauthorizedError("Organization not found")
        return AuthMeResponse.model_validate({"user": user, "organization": org})

    async def update_organization(
        self,
        organization_id: uuid.UUID,
        payload: OrganizationUpdateRequest,
        *,
        actor_user_id: uuid.UUID,
    ) -> OrganizationOut:
        org = await self._repo.get_organization_by_id(organization_id)
        if not org:
            raise NotFoundError("Organization not found")
        if payload.name is not None:
            org.name = payload.name.strip()
        if payload.dlt_entity_id is not None:
            org.dlt_entity_id = payload.dlt_entity_id.strip() or None
        if payload.default_timezone is not None:
            org.default_timezone = payload.default_timezone.strip()
        if payload.compliance_settings_json is not None:
            org.compliance_settings_json = payload.compliance_settings_json
        if payload.data_retention_days is not None:
            org.data_retention_days = payload.data_retention_days

        self._repo.add_audit_event(
            organization_id=org.id,
            actor_user_id=actor_user_id,
            action="organization.update",
            resource_type="organization",
            resource_id=str(org.id),
            metadata={
                "name": org.name,
                "dlt_entity_id": org.dlt_entity_id,
                "default_timezone": org.default_timezone,
                "data_retention_days": org.data_retention_days,
            },
        )
        await self._session.commit()
        await self._session.refresh(org)
        return OrganizationOut.model_validate(org)
