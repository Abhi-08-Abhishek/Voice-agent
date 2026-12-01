from __future__ import annotations

import base64
import logging
from typing import Any

import httpx
import jwt
from jwt import PyJWKClient

from agent_core.constants import CLERK_API_BASE
from app.core.config import get_settings
from app.core.exceptions import UnauthorizedError

logger = logging.getLogger(__name__)

_jwks_client: PyJWKClient | None = None
_clerk_domain: str | None = None


def get_clerk_domain() -> str:
    global _clerk_domain
    if _clerk_domain:
        return _clerk_domain

    settings = get_settings()
    pk = settings.clerk_publishable_key.strip()
    if not pk:
        raise UnauthorizedError("CLERK_PUBLISHABLE_KEY is not configured")

    try:
        parts = pk.split("_")
        payload = parts[2] if len(parts) >= 3 else parts[-1]
        padding = "=" * (-len(payload) % 4)
        domain = base64.b64decode(payload + padding).decode("utf-8").rstrip("$")
        _clerk_domain = domain
        return domain
    except Exception as exc:
        logger.error(f"Failed to decode Clerk publishable key: {exc}")
        raise UnauthorizedError("Invalid CLERK_PUBLISHABLE_KEY format") from exc


def get_jwks_client() -> PyJWKClient:
    global _jwks_client
    if _jwks_client is None:
        domain = get_clerk_domain()
        jwks_url = f"https://{domain}/.well-known/jwks.json"
        _jwks_client = PyJWKClient(jwks_url, cache_jwk_set=True, lifespan=3600)
    return _jwks_client


def verify_clerk_token(token: str) -> dict[str, Any]:
    """Verify an RS256 JWT issued by Clerk."""
    try:
        jwks_client = get_jwks_client()
        signing_key = jwks_client.get_signing_key_from_jwt(token)
        domain = get_clerk_domain()
        expected_issuer = f"https://{domain}"

        # Decode and verify RS256 token with 60s leeway for clock skew
        payload = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            issuer=expected_issuer,
            leeway=60,
            options={"verify_exp": True, "verify_iss": True},
        )
        return payload
    except Exception as exc:
        logger.warning(f"Clerk token verification failed: {exc}")
        raise UnauthorizedError(f"Invalid or expired Clerk token: {exc}") from exc


async def fetch_clerk_user_profile(clerk_user_id: str) -> dict[str, Any]:
    """Fetch user details directly from Clerk Backend API."""
    settings = get_settings()
    secret_key = settings.clerk_secret_key.strip()
    if not secret_key:
        raise UnauthorizedError("CLERK_SECRET_KEY is not configured")

    headers = {
        "Authorization": f"Bearer {secret_key}",
        "Content-Type": "application/json",
    }
    url = f"{CLERK_API_BASE}/users/{clerk_user_id}"

    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(url, headers=headers)
        if resp.status_code != 200:
            logger.error(f"Failed to fetch Clerk profile for {clerk_user_id}: {resp.text}")
            return {}
        return resp.json()
