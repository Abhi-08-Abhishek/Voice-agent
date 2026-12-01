from __future__ import annotations

from functools import lru_cache
from typing import Literal

from cryptography.fernet import Fernet
from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from agent_core.config import ENV_FILES


class WorkerSettings(BaseSettings):
    """Typed environment settings for the real-time voice worker."""

    model_config = SettingsConfigDict(
        env_file=ENV_FILES,
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: Literal["development", "test", "staging", "production"] = "development"
    debug: bool = Field(default=False, validation_alias="VOICE_AGENT_DEBUG")

    # Control-plane DB & Redis
    database_url: str = Field(min_length=1)
    redis_url: str = Field(min_length=1)
    encryption_key: str = ""

    # LiveKit Server
    livekit_url: str = ""
    livekit_internal_url: str | None = None
    livekit_api_key: str = ""
    livekit_api_secret: str = ""
    livekit_agent_name: str = "sales-voice-agent"

    # Observability
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_host: str = Field(
        default="https://cloud.langfuse.com",
        validation_alias=AliasChoices("LANGFUSE_BASE_URL", "LANGFUSE_HOST"),
    )

    @model_validator(mode="after")
    def validate_runtime(self) -> WorkerSettings:
        if not self.database_url.startswith("postgresql+asyncpg://"):
            raise ValueError("DATABASE_URL must use PostgreSQL with asyncpg")
        if not self.encryption_key:
            raise ValueError("Set the persistent ENCRYPTION_KEY used by the API")
        Fernet(self.encryption_key.encode("ascii"))
        if not self.livekit_url or not self.livekit_api_key or not self.livekit_api_secret:
            raise ValueError("Configure the LiveKit URL, API key, and API secret")
        return self


@lru_cache(maxsize=1)
def get_worker_settings() -> WorkerSettings:
    return WorkerSettings()
