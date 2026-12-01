from __future__ import annotations

from typing import Literal

from cryptography.fernet import Fernet
from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from agent_core.config import ENV_FILES


class Settings(BaseSettings):
    """Typed application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=ENV_FILES,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    app_name: str = "Enterprise AI Voice Sales Platform"
    app_env: Literal["development", "test", "staging", "production"] = "development"
    debug: bool = Field(default=False, validation_alias="VOICE_AGENT_DEBUG")
    api_v1_prefix: str = "/api/v1"
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
    )

    # Security & Encryption
    jwt_secret_key: str = ""
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = "voice-sales-platform"
    encryption_key: str = ""
    suppression_hash_key: str = Field(min_length=32)

    # Clerk Authentication
    clerk_publishable_key: str = Field(
        default="",
        validation_alias=AliasChoices("CLERK_PUBLISHABLE_KEY", "NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY"),
    )
    clerk_secret_key: str = ""

    # Database & Cache
    database_url: str = Field(min_length=1)
    database_echo: bool = False
    redis_url: str = Field(min_length=1)

    # Object Storage & Background Jobs
    local_storage_dir: str = "./storage"
    s3_endpoint_url: str | None = None
    s3_public_endpoint_url: str | None = None
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_bucket_recordings: str = "voice-recordings"
    s3_bucket_knowledge: str = "knowledge-docs"
    s3_region: str = "ap-south-1"
    arq_enabled: bool = True
    widget_session_minutes: int = Field(default=60, ge=1, le=1440)
    widget_requests_per_minute: int = Field(default=20, ge=1)
    widget_tenant_daily_requests: int = Field(default=1000, ge=1)
    widget_max_active_voice_sessions: int = Field(default=5, ge=1)
    tool_approval_minutes: int = Field(default=15, ge=1, le=60)

    # LiveKit & Telephony
    livekit_url: str = ""
    livekit_internal_url: str | None = None
    livekit_api_key: str = ""
    livekit_api_secret: str = ""
    livekit_agent_name: str = "sales-voice-agent"
    livekit_webhook_auth_verify: bool = True
    sip_recording_enabled: bool = True
    s3_presign_expires_seconds: int = 3600
    public_tunnel_url: str = ""

    @model_validator(mode="after")
    def _validate_security_settings(self) -> Settings:
        if (
            len(self.jwt_secret_key) < 32
            or "dev-insecure" in self.jwt_secret_key
            or "replace-with" in self.jwt_secret_key
        ):
            raise ValueError("Set a persistent JWT_SECRET_KEY with at least 32 characters")
        if not self.encryption_key or "replace-with" in self.encryption_key:
            raise ValueError("Set a persistent ENCRYPTION_KEY shared by the API and workers")
        if "replace-with" in self.suppression_hash_key:
            raise ValueError("Set a persistent SUPPRESSION_HASH_KEY")
        if not self.database_url.startswith("postgresql+asyncpg://"):
            raise ValueError("DATABASE_URL must use PostgreSQL with asyncpg")
        Fernet(self.encryption_key.encode("ascii"))
        return self


def get_settings() -> Settings:
    """Load settings with process environment taking precedence over project env files."""
    return Settings()
