from __future__ import annotations

import logging
import uuid
from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from agent_core.constants import DEFAULT_TIMEZONE
from app.core.clerk import fetch_clerk_user_profile, verify_clerk_token
from app.core.config import Settings, get_settings
from app.core.exceptions import ForbiddenError, UnauthorizedError
from app.db.models.identity import Organization, User
from app.db.session import get_db_session
from app.repositories.identity_repo import IdentityRepository
from app.services.telephony_service import LiveKitGateway, LiveKitSDKGateway

logger = logging.getLogger(__name__)

_bearer_scheme = HTTPBearer(auto_error=False)


def get_livekit_gateway(
    settings: Settings = Depends(get_settings),
) -> LiveKitGateway:
    """Provide the LiveKit SIP/Egress RPC gateway (overridable in tests)."""
    return LiveKitSDKGateway(settings)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> User:
    """Authenticate Clerk and return an active tenant-scoped user."""
    if not credentials or credentials.scheme.lower() != "bearer":
        raise UnauthorizedError("Authentication credentials were not provided")

    token = credentials.credentials
    repo = IdentityRepository(session)

    # 1. Attempt Clerk RS256 Token Verification
    clerk_claims: dict[str, Any] | None = None
    try:
        clerk_claims = verify_clerk_token(token)
    except Exception:
        clerk_claims = None

    if clerk_claims and "sub" in clerk_claims:
        clerk_user_id = str(clerk_claims["sub"])
        user = await repo.get_user_by_clerk_id(clerk_user_id)

        if not user:
            # First-time login: JIT Provision Dedicated Organization (Tier 1 Tenant Isolation)
            logger.info(
                f"Provisioning dedicated tenant organization for Clerk user {clerk_user_id}"
            )
            profile = await fetch_clerk_user_profile(clerk_user_id)

            email_list = profile.get("email_addresses", [])
            primary_email_id = profile.get("primary_email_address_id")
            primary_email = next(
                (item for item in email_list if item.get("id") == primary_email_id), None
            )
            if (
                not primary_email
                or primary_email.get("verification", {}).get("status") != "verified"
                or not primary_email.get("email_address")
            ):
                raise ForbiddenError("Verify your primary email before creating a workspace")
            email = primary_email["email_address"].strip().lower()

            first_name = profile.get("first_name") or ""
            last_name = profile.get("last_name") or ""
            full_name = (
                f"{first_name} {last_name}".strip() or clerk_claims.get("name") or "Workspace Admin"
            )

            # Check if user already exists by email
            existing_user = await repo.get_user_by_email(email)
            if existing_user:
                raise ForbiddenError(
                    "This email belongs to an existing account. Sign in with its linked identity."
                )
            else:
                target_org = Organization(
                    name=f"{full_name}'s Workspace",
                    slug=f"org-{uuid.uuid4().hex}",
                    default_timezone=DEFAULT_TIMEZONE,
                )
                repo.add_organization(target_org)
                await session.flush()

                # Create owner user linked to this dedicated organization
                new_user = User(
                    organization_id=target_org.id,
                    email=email.lower(),
                    full_name=full_name,
                    clerk_user_id=clerk_user_id,
                    role="owner",
                    is_active=True,
                )
                repo.add_user(new_user)
                repo.add_audit_event(
                    organization_id=target_org.id,
                    actor_user_id=None,
                    action="tenant.provisioned",
                    resource_type="organization",
                    resource_id=str(target_org.id),
                    metadata={"clerk_user_id": clerk_user_id, "email": email},
                )
                try:
                    await session.commit()
                    await session.refresh(new_user)
                    user = new_user
                except IntegrityError:
                    await session.rollback()
                    user = await repo.get_user_by_clerk_id(clerk_user_id)
                    if user is None:
                        raise ForbiddenError(
                            "This account could not be provisioned; sign in with its linked "
                            "identity"
                        ) from None

        if not user or not user.is_active:
            raise UnauthorizedError("User account is inactive or disabled")

        org = await repo.get_organization_by_id(user.organization_id)
        if not org or not org.is_active:
            raise ForbiddenError("Organization is inactive")

        return user

    raise UnauthorizedError("A valid Clerk session is required")


def require_roles(
    *allowed_roles: str,
) -> Callable[[User], Coroutine[Any, Any, User]]:
    """Require the authenticated user to hold one of the permitted RBAC roles."""

    async def _check_role(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed_roles:
            raise ForbiddenError("Insufficient permissions for this operation")
        return current_user

    return _check_role
