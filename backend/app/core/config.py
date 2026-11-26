from __future__ import annotations

from pathlib import Path
from typing import Literal

import dotenv
from cryptography.fernet import Fernet
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "Enterprise AI Voice Sales Platform"
    app_env: Literal["development", "test", "staging", "production"] = "development"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
    )

    # Security & Encryption
    jwt_secret_key: str = "dev-insecure-jwt-secret-change-before-production-32chars"
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = "voice-sales-platform"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7
    encryption_key: str = ""

    # Clerk Authentication
    clerk_publishable_key: str = ""
    clerk_secret_key: str = ""

    # Database & Cache
    database_url: str = (
        "postgresql+asyncpg://voiceagent:voiceagent_dev_pass@localhost:5432/voiceagent"
    )
    database_echo: bool = False
    redis_url: str = "redis://localhost:6379/0"

    # Object Storage & Background Jobs
    local_storage_dir: str = "./storage"
    s3_endpoint_url: str | None = None
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_bucket_recordings: str = "voice-recordings"
    s3_bucket_knowledge: str = "knowledge-docs"
    s3_region: str = "ap-south-1"
    arq_enabled: bool = False

    # LiveKit & Telephony
    livekit_url: str = ""
    livekit_api_key: str = ""
    livekit_api_secret: str = ""
    livekit_agent_name: str = "sales-voice-agent"
    livekit_webhook_auth_verify: bool = True
    sip_recording_enabled: bool = True
    s3_presign_expires_seconds: int = 3600
    public_tunnel_url: str = "https://earning-pregnant-attending-signed.trycloudflare.com"

    @model_validator(mode="after")
    def _validate_security_settings(self) -> Settings:
        if self.app_env in {"staging", "production"}:
            if len(self.jwt_secret_key) < 32 or "dev-insecure" in self.jwt_secret_key:
                raise ValueError(
                    "JWT_SECRET_KEY must be a strong secret (>=32 chars) in staging/production"
                )
            if not self.encryption_key or "replace-with" in self.encryption_key:
                raise ValueError("ENCRYPTION_KEY must be configured in staging/production")
        if not self.encryption_key:
            # Generate deterministic dev/test-only fallback only if unset in dev/test;
            # production rejects empty encryption_key above.
            object.__setattr__(
                self,
                "encryption_key",
                Fernet.generate_key().decode("ascii"),
            )
        else:
            # Validate Fernet key early
            Fernet(self.encryption_key.encode("ascii"))
        return self


def get_settings() -> Settings:
    """Return settings refreshed from environment files."""
    env_paths = [
        Path(".env"),
        Path("../.env"),
        Path(__file__).resolve().parent.parent.parent / ".env",
        Path(__file__).resolve().parent.parent.parent.parent / ".env",
    ]
    target_env = next((p for p in env_paths if p.is_file()), None)
    if target_env:
        vals = dotenv.dotenv_values(target_env)
        # Explicitly apply livekit and other critical settings
        kwargs = {}
        for k, v in vals.items():
            if v is not None and hasattr(Settings, k.lower()):
                kwargs[k.lower()] = v
        return Settings(_env_file=str(target_env), **kwargs)
    return Settings()
