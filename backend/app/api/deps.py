from __future__ import annotations

import logging
import uuid
from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clerk import fetch_clerk_user_profile, verify_clerk_token
from app.core.config import Settings, get_settings
from app.core.exceptions import ForbiddenError, UnauthorizedError
from app.core.security import decode_token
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
    """Authenticate Bearer JWT (Clerk RS256 or Legacy HS256) and return active tenant-scoped user."""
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
            logger.info(f"Provisioning dedicated tenant organization for Clerk user {clerk_user_id}")
            profile = await fetch_clerk_user_profile(clerk_user_id)

            email_list = profile.get("email_addresses", [])
            primary_email_id = profile.get("primary_email_address_id")
            email = None
            for e in email_list:
                if e.get("id") == primary_email_id:
                    email = e.get("email_address")
                    break
            if not email and email_list:
                email = email_list[0].get("email_address")
            if not email:
                email = clerk_claims.get("email") or f"{clerk_user_id}@clerk.user"

            first_name = profile.get("first_name") or ""
            last_name = profile.get("last_name") or ""
            full_name = f"{first_name} {last_name}".strip() or clerk_claims.get("name") or "Workspace Admin"

            # Check if user already exists by email
            existing_user = await repo.get_user_by_email(email)
            if existing_user:
                existing_user.clerk_user_id = clerk_user_id
                user = existing_user
                await session.commit()
                await session.refresh(user)
            else:
                # Check if there is an existing unowned organization to claim (e.g. from initial setup)
                from sqlalchemy import select
                unowned_org_stmt = select(Organization).where(~Organization.users.any())
                unowned_org = (await session.execute(unowned_org_stmt)).scalars().first()

                if unowned_org:
                    target_org = unowned_org
                    target_org.name = f"{full_name}'s Workspace"
                    await session.flush()
                else:
                    # Create dedicated private tenant Organization (Tier 1 Tenant Isolation)
                    slug_suffix = uuid.uuid4().hex[:8]
                    target_org = Organization(
                        name=f"{full_name}'s Workspace",
                        slug=f"org-{slug_suffix}",
                        plan_tier="starter",
                        default_timezone="Asia/Kolkata",
                        data_retention_days=180,
                        is_active=True,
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
                await session.commit()
                await session.refresh(new_user)
                user = new_user

        if not user or not user.is_active:
            raise UnauthorizedError("User account is inactive or disabled")

        org = await repo.get_organization_by_id(user.organization_id)
        if not org or not org.is_active:
            raise ForbiddenError("Organization is inactive")

        return user

    # 2. Fallback: Internal / Legacy HS256 Token Verification
    claims = decode_token(
        token,
        secret_key=settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
        issuer=settings.jwt_issuer,
        expected_type="access",
    )

    try:
        user_id = uuid.UUID(claims["sub"])
        org_id = uuid.UUID(claims["org_id"])
    except (KeyError, ValueError) as exc:
        raise UnauthorizedError("Malformed authentication claims") from exc

    user = await repo.get_user_by_id(user_id)
    if not user or not user.is_active or user.organization_id != org_id:
        raise UnauthorizedError("User account is inactive or unavailable")

    org = await repo.get_organization_by_id(org_id)
    if not org or not org.is_active:
        raise ForbiddenError("Organization is inactive")

    return user


def require_roles(
    *allowed_roles: str,
) -> Callable[[User], Coroutine[Any, Any, User]]:
    """Require the authenticated user to hold one of the permitted RBAC roles."""

    async def _check_role(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed_roles:
            raise ForbiddenError("Insufficient permissions for this operation")
        return current_user

    return _check_role
