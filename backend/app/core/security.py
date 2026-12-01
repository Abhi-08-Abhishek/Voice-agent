from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from cryptography.fernet import Fernet, InvalidToken

from app.core.exceptions import UnauthorizedError, ValidationDomainError


def suppression_digest(phone: str, organization_id: uuid.UUID, key: str) -> str:
    value = f"{organization_id}:{phone.strip()}".encode()
    return "hmac1:" + hmac.new(key.encode(), value, hashlib.sha256).hexdigest()[:24]


def create_token(
    *,
    subject: str,
    organization_id: str,
    role: str,
    token_type: str,
    secret_key: str,
    algorithm: str,
    issuer: str,
    expires_delta: timedelta,
) -> str:
    """Create a signed visitor session token."""
    now = datetime.now(UTC)
    payload = {
        "sub": subject,
        "org_id": organization_id,
        "role": role,
        "type": token_type,
        "iss": issuer,
        "jti": str(uuid.uuid4()),
        "iat": now,
        "exp": now + expires_delta,
    }
    return jwt.encode(payload, secret_key, algorithm=algorithm)


def decode_token(
    token: str,
    *,
    secret_key: str,
    algorithm: str,
    issuer: str,
    expected_type: str,
) -> dict[str, Any]:
    """Decode and validate a JWT token, enforcing token type and issuer."""
    try:
        payload = jwt.decode(
            token,
            secret_key,
            algorithms=[algorithm],
            issuer=issuer,
            options={"require": ["sub", "org_id", "role", "type", "exp", "iss"]},
        )
    except jwt.PyJWTError as exc:
        raise UnauthorizedError("Invalid or expired authentication token") from exc

    if payload.get("type") != expected_type:
        raise UnauthorizedError(f"Expected {expected_type} token")
    return payload


class SecretCipher:
    """Authenticated symmetric cipher for encrypting provider & trunk credentials at rest."""

    def __init__(self, fernet_key: str) -> None:
        self._fernet = Fernet(fernet_key.encode("ascii"))

    def encrypt_dict(self, data: dict[str, Any]) -> str:
        """Serialize and encrypt a credentials dictionary."""
        raw = json.dumps(data, separators=(",", ":"), sort_keys=True).encode("utf-8")
        return self._fernet.encrypt(raw).decode("ascii")

    def decrypt_dict(self, ciphertext: str) -> dict[str, Any]:
        """Decrypt and deserialize a credentials dictionary."""
        try:
            raw = self._fernet.decrypt(ciphertext.encode("ascii"))
            parsed = json.loads(raw.decode("utf-8"))
        except (InvalidToken, json.JSONDecodeError) as exc:
            raise ValidationDomainError("Unable to decrypt stored credentials") from exc
        if not isinstance(parsed, dict):
            raise ValidationDomainError("Decrypted credentials payload is malformed")
        return parsed


def mask_secret(value: str) -> str:
    """Return a non-reversible masked representation of a secret string."""
    cleaned = value.strip()
    if len(cleaned) <= 8:
        return "****"
    return f"{cleaned[:3]}...{cleaned[-4:]}"


def mask_credentials_dict(data: dict[str, Any]) -> dict[str, str]:
    """Produce masked hints for all credential keys without exposing plaintext."""
    hints: dict[str, str] = {}
    for key, val in data.items():
        if val is None:
            continue
        hints[str(key)] = mask_secret(str(val))
    return hints
