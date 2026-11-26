from __future__ import annotations


class ProviderConfigurationError(RuntimeError):
    """Raised when a configured STT/TTS/LLM/Realtime provider cannot be initialized."""
