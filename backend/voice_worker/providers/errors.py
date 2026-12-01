from __future__ import annotations


class ProviderConfigurationError(ValueError):
    """Raised when a configured STT/TTS/LLM/Realtime provider cannot be initialized."""
