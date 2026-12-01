from __future__ import annotations

from enum import StrEnum


class SalesStage(StrEnum):
    INTRODUCTION = "INTRODUCTION"
    DISCOVERY = "DISCOVERY"
    QUALIFICATION = "QUALIFICATION"
    PRODUCT_DISCUSSION = "PRODUCT_DISCUSSION"
    OBJECTION_HANDLING = "OBJECTION_HANDLING"
    INTEREST_CONFIRMATION = "INTEREST_CONFIRMATION"
    APPOINTMENT = "APPOINTMENT"
    HUMAN_HANDOFF = "HUMAN_HANDOFF"
    CLOSING = "CLOSING"
    COMPLETED = "COMPLETED"


PROVIDER_CATEGORIES: tuple[str, ...] = (
    "stt",
    "tts",
    "llm",
    "realtime",
    "mcp",
    "crm",
    "composio",
    "graph",
)

MCP_TRANSPORTS: tuple[str, ...] = ("auto", "streamable_http", "sse")

COMPOSIO_MCP_URL = "https://connect.composio.dev/mcp"
COMPOSIO_V3_BASE = "https://backend.composio.dev/api/v3"
COMPOSIO_DASHBOARD_CONNECT_URL = "https://dashboard.composio.dev/~/connect"
COMPOSIO_SETTINGS_URL = "https://app.composio.dev/settings"

TWILIO_API_BASE = "https://api.twilio.com/2010-04-01"
CLERK_API_BASE = "https://api.clerk.com/v1"

DEFAULT_TIMEZONE = "Asia/Kolkata"
DEFAULT_CALL_TIMEOUT_SECONDS = 30
DEFAULT_MAX_DURATION_SECONDS = 900

OPENAI_EMBEDDINGS_URL = "https://api.openai.com/v1/embeddings"
OPENAI_MODERATION_URL = "https://api.openai.com/v1/moderations"

OPENAI_COMPAT_CHAT_URLS: dict[str, str] = {
    "openai": "https://api.openai.com/v1/chat/completions",
    "groq": "https://api.groq.com/openai/v1/chat/completions",
    "google": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
    "sarvam": "https://api.sarvam.ai/v1/chat/completions",
}

DEFAULT_EMBEDDING_MODEL = "text-embedding-3-small"

DEFAULT_CHAT_MODELS: dict[str, str] = {
    "openai": "gpt-4o-mini",
    "groq": "openai/gpt-oss-120b",
    "google": "gemini-2.0-flash",
    "gemini": "gemini-2.0-flash",
    "sarvam": "sarvam-m",
}

DEFAULT_VOICE_LLM_MODELS: dict[str, str] = {
    "openai": "gpt-4o-mini",
    "groq": "openai/gpt-oss-120b",
    "google": "gemini-2.5-flash",
    "gemini": "gemini-2.5-flash",
    "sarvam": "sarvam-105b-conversations",
}

DEFAULT_STT_MODELS: dict[str, str] = {
    "sarvam": "saaras:v4",
    "deepgram": "nova-3",
    "groq": "whisper-large-v3-turbo",
}

DEFAULT_TTS_MODELS: dict[str, str] = {
    "cartesia": "sonic-3",
    "sarvam": "bulbul:v3",
    "elevenlabs": "eleven_turbo_v2_5",
    "elevenlabs_indic": "eleven_multilingual_v2",
    "groq": "canopylabs/orpheus-v1-english",
}

DEFAULT_REALTIME_MODELS: dict[str, str] = {
    "google": "gemini-2.0-flash-live-001",
    "gemini": "gemini-2.0-flash-live-001",
    "openai": "gpt-realtime",
}

GROQ_LEGACY_MODEL_REMAP: dict[str, str] = {
    "llama-3.3-70b-versatile": "openai/gpt-oss-120b",
    "llama-3.1-70b-versatile": "openai/gpt-oss-120b",
    "llama3-70b-8192": "openai/gpt-oss-120b",
    "llama3-8b-8192": "openai/gpt-oss-120b",
}

SARVAM_LEGACY_SPEAKER_MAP: dict[str, str] = {
    "meera": "kavya",
    "pavithra": "ritu",
    "mahesh": "aditya",
    "arvind": "rohan",
    "amartya": "amit",
    "ananya": "priya",
}

DEFAULT_GUARDRAIL_REFUSAL = (
    "I can only assist with product information, scheduling, and customer support. "
    "How can I help you with that today?"
)


def normalize_voice_llm_model(provider_key: str, model: str) -> str:
    if not model.strip():
        raise ValueError(f"Select a model for {provider_key}")
    return model.strip()


def normalize_chat_model(provider_key: str, model: str) -> str:
    chosen = normalize_voice_llm_model(provider_key, model)
    if "realtime" in chosen.lower() or "live" in chosen.lower():
        raise ValueError("This model only supports realtime voice. Select a text model for chat.")
    return chosen
