from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from cryptography.fernet import Fernet, InvalidToken
import asyncio
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher

from app.core.exceptions import UnauthorizedError, ValidationDomainError

# Tuned Argon2id hasher (OWASP recommended interactive threshold: 1 pass, 19MB RAM, 1 thread)
# Prevents ~2.1s CPU freeze per login while remaining resistant to GPU cracking
_password_hasher = PasswordHash(
    (Argon2Hasher(time_cost=1, memory_cost=19456, parallelism=1),)
)


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _password_hasher.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plaintext password against an Argon2id hash."""
    return _password_hasher.verify(plain_password, hashed_password)


def verify_and_update_password(plain_password: str, hashed_password: str) -> tuple[bool, str | None]:
    """Verify plaintext password and return updated hash if parameters changed."""
    return _password_hasher.verify_and_update(plain_password, hashed_password)


async def hash_password_async(password: str) -> str:
    """Hash password in thread pool to prevent blocking the async event loop."""
    return await asyncio.to_thread(hash_password, password)


async def verify_password_async(plain_password: str, hashed_password: str) -> bool:
    """Verify password in thread pool to prevent blocking the async event loop."""
    return await asyncio.to_thread(verify_password, plain_password, hashed_password)


async def verify_and_update_password_async(plain_password: str, hashed_password: str) -> tuple[bool, str | None]:
    """Verify password and check for parameter upgrade in thread pool."""
    return await asyncio.to_thread(verify_and_update_password, plain_password, hashed_password)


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
    """Create a signed JWT access or refresh token."""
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
