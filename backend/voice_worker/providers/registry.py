from __future__ import annotations

import inspect
from typing import Any

from livekit.plugins import cartesia, deepgram, elevenlabs, google, groq, openai, sarvam

from voice_worker.providers.errors import ProviderConfigurationError


def _language(languages: list[str], override: str | None) -> str:
    if not override and not languages:
        raise ProviderConfigurationError("Select at least one language")
    value = (override or languages[0]).lower()
    return {"en": "en-IN", "hi": "hi-IN", "hinglish": "hi-IN", "auto": "unknown"}.get(value, value)


def _build(adapter: Any, config: dict[str, Any] | None, **selected: Any) -> Any:
    options = dict(config or {})
    options.pop("chat_model", None)
    unknown = options.keys() - inspect.signature(adapter).parameters.keys()
    if unknown:
        raise ProviderConfigurationError(
            f"Unsupported {adapter.__name__} options: {', '.join(sorted(unknown))}"
        )
    options.update(selected)
    return adapter(**options)


def _require_model(model: str) -> str:
    if not model.strip():
        raise ProviderConfigurationError("Select an explicit provider model")
    return model.strip()


def build_stt(
    *,
    provider_key: str,
    model: str,
    api_key: str,
    supported_languages: list[str],
    language_override: str | None = None,
    extra_config: dict[str, Any] | None = None,
) -> Any:
    if not api_key:
        raise ProviderConfigurationError(f"Missing API key for STT provider '{provider_key}'")
    model = _require_model(model)
    language = _language(supported_languages, language_override)
    multi = len(supported_languages) > 1 and not language_override
    adapters = {
        "sarvam": sarvam.STT,
        "deepgram": deepgram.STT,
        "groq": groq.STT,
        "cartesia": cartesia.STT,
    }
    adapter = adapters.get(provider_key)
    if not adapter:
        raise ProviderConfigurationError(f"Unsupported STT provider '{provider_key}'")
    cfg = dict(extra_config or {})
    if provider_key == "sarvam":
        language = cfg.pop("language", "unknown" if multi else language)
        if language == "auto":
            language = "unknown"
    elif provider_key == "deepgram":
        language = cfg.pop("language", "multi" if multi else language.split("-")[0])
    else:
        language = cfg.pop("language", language.split("-")[0])
    return _build(adapter, cfg, api_key=api_key, model=model, language=language)


def build_tts(
    *,
    provider_key: str,
    model: str,
    voice_id: str,
    speaking_speed: float,
    api_key: str,
    supported_languages: list[str],
    language_override: str | None = None,
    extra_config: dict[str, Any] | None = None,
) -> Any:
    model = _require_model(model)
    if not voice_id or voice_id == "default":
        raise ProviderConfigurationError("Select an explicit voice")
    language = _language(supported_languages, language_override)
    if language in {"auto", "unknown"}:
        raise ProviderConfigurationError("TTS requires an explicit spoken language")
    cfg = dict(extra_config or {})
    if provider_key in {"google", "gemini"}:
        if not cfg.get("credentials_info"):
            raise ProviderConfigurationError(
                "Google Cloud TTS requires service_account credentials"
            )
        return _build(
            google.TTS,
            cfg,
            model_name=model,
            voice_name=voice_id,
            language=language,
            speaking_rate=speaking_speed,
        )
    if not api_key:
        raise ProviderConfigurationError(f"Missing API key for TTS provider '{provider_key}'")
    if provider_key == "cartesia":
        return _build(
            cartesia.TTS,
            cfg,
            api_key=api_key,
            model=model,
            voice=voice_id,
            language=cfg.get("language", language.split("-")[0]),
            speed=speaking_speed,
        )
    if provider_key == "sarvam":
        return _build(
            sarvam.TTS,
            cfg,
            api_key=api_key,
            model=model,
            speaker=voice_id,
            target_language_code=cfg.get("target_language_code", language),
            pace=speaking_speed,
        )
    if provider_key == "elevenlabs":
        voice_settings = cfg.pop("voice_settings", None)
        if voice_settings:
            cfg["voice_settings"] = elevenlabs.VoiceSettings(
                **{**voice_settings, "speed": speaking_speed}
            )
        elif speaking_speed != 1:
            raise ProviderConfigurationError("ElevenLabs speed requires explicit voice_settings")
        return _build(
            elevenlabs.TTS,
            cfg,
            api_key=api_key,
            model=model,
            voice_id=voice_id,
            language=cfg.get("language", language.split("-")[0]),
        )
    if provider_key == "groq":
        if language.split("-")[0] != "en" or speaking_speed != 1:
            raise ProviderConfigurationError("Groq TTS supports English at its native speed")
        return _build(groq.TTS, cfg, api_key=api_key, model=model, voice=voice_id)
    raise ProviderConfigurationError(f"Unsupported TTS provider '{provider_key}'")


def build_llm(
    *,
    provider_key: str,
    model: str,
    temperature: float,
    api_key: str,
    extra_config: dict[str, Any] | None = None,
) -> Any:
    if not api_key:
        raise ProviderConfigurationError(f"Missing API key for LLM provider '{provider_key}'")
    adapters = {
        "openai": openai.LLM,
        "groq": groq.LLM,
        "google": google.LLM,
        "gemini": google.LLM,
        "sarvam": sarvam.LLM,
    }
    adapter = adapters.get(provider_key)
    if not adapter:
        raise ProviderConfigurationError(f"Unsupported LLM provider '{provider_key}'")
    return _build(
        adapter, extra_config, api_key=api_key, model=_require_model(model), temperature=temperature
    )


def build_realtime_model(
    *,
    provider_key: str,
    model: str,
    voice_id: str,
    temperature: float,
    api_key: str,
    instructions: str,
    extra_config: dict[str, Any] | None = None,
) -> Any:
    if not api_key or not voice_id or voice_id == "default":
        raise ProviderConfigurationError(
            "Realtime voice requires credentials and an explicit voice"
        )
    if provider_key in {"google", "gemini"}:
        return _build(
            google.realtime.RealtimeModel,
            extra_config,
            model=_require_model(model),
            api_key=api_key,
            voice=voice_id,
            temperature=temperature,
            instructions=instructions,
        )
    if provider_key == "openai":
        return _build(
            openai.realtime.RealtimeModel,
            extra_config,
            model=_require_model(model),
            api_key=api_key,
            voice=voice_id,
            temperature=temperature,
        )
    raise ProviderConfigurationError(f"Unsupported Realtime provider '{provider_key}'")


def validate_provider_options(provider_key: str, capability: str, config: dict[str, Any]) -> None:
    adapters = {
        "stt": {
            "sarvam": sarvam.STT,
            "deepgram": deepgram.STT,
            "groq": groq.STT,
            "cartesia": cartesia.STT,
        },
        "tts": {
            "sarvam": sarvam.TTS,
            "cartesia": cartesia.TTS,
            "elevenlabs": elevenlabs.TTS,
            "groq": groq.TTS,
            "google": google.TTS,
            "gemini": google.TTS,
        },
        "llm": {
            "openai": openai.LLM,
            "groq": groq.LLM,
            "google": google.LLM,
            "gemini": google.LLM,
            "sarvam": sarvam.LLM,
        },
        "realtime": {
            "openai": openai.realtime.RealtimeModel,
            "google": google.realtime.RealtimeModel,
            "gemini": google.realtime.RealtimeModel,
        },
    }
    adapter = adapters.get(capability, {}).get(provider_key)
    if adapter is None:
        raise ProviderConfigurationError(f"Unsupported {capability} provider: {provider_key}")
    unknown = config.keys() - inspect.signature(adapter).parameters.keys() - {"chat_model"}
    if unknown:
        raise ProviderConfigurationError(
            f"Unsupported {capability} options: {', '.join(sorted(unknown))}"
        )
