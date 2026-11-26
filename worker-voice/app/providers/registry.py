from __future__ import annotations

from typing import Any

from livekit.plugins import cartesia, deepgram, elevenlabs, google, groq, openai, sarvam

from app.providers.errors import ProviderConfigurationError


def _primary_language_code(
    supported_languages: list[str], language_override: str | None
) -> str:
    lang = (language_override or (supported_languages[0] if supported_languages else "en")).lower()
    mapping = {
        "auto": "unknown",
        "en": "en-IN",
        "hi": "hi-IN",
        "hinglish": "hi-IN",
    }
    return mapping.get(lang, lang)


def _has_indic_language(
    supported_languages: list[str], language_override: str | None
) -> bool:
    langs = (
        [language_override.lower()]
        if language_override
        else [x.lower() for x in supported_languages]
    )
    return any(lang in {"hi", "hi-in", "hinglish"} for lang in langs)


def build_stt(
    *,
    provider_key: str,
    model: str,
    api_key: str,
    supported_languages: list[str],
    language_override: str | None = None,
    extra_config: dict[str, Any] | None = None,
) -> Any:
    """Instantiate a streaming or configured STT adapter without silent fallback."""
    if not api_key:
        raise ProviderConfigurationError(f"Missing API key for STT provider '{provider_key}'")

    key = provider_key.strip().lower()
    cfg = extra_config or {}
    multi_lang = len(supported_languages) > 1 or _has_indic_language(
        supported_languages, language_override
    )

    if key == "sarvam":
        # 'unknown' enables Sarvam auto-detection across English, Hindi, and Hinglish.
        # Note: 'auto' is rejected by saaras:v4; it must always be normalized to 'unknown'.
        raw_lang = str(cfg.get("language") or cfg.get("language_code") or "").strip().lower()
        if not raw_lang or raw_lang in {"auto", "unknown"}:
            stt_lang = (
                _primary_language_code(supported_languages, language_override)
                if language_override
                else ("unknown" if multi_lang else "en-IN")
            )
        else:
            stt_lang = raw_lang

        if stt_lang in {"auto", "unknown"}:
            stt_lang = "unknown"

        return sarvam.STT(
            language=stt_lang,
            model=model or "saaras:v4",
            mode=str(cfg.get("mode", "transcribe")),
            api_key=api_key,
        )

    if key == "deepgram":
        dg_lang = "multi" if multi_lang and not language_override else _primary_language_code(
            supported_languages, language_override
        ).split("-")[0]
        return deepgram.STT(
            model=model or "nova-3",
            language=str(cfg.get("language", dg_lang)),
            detect_language=bool(cfg.get("detect_language", multi_lang)),
            api_key=api_key,
        )

    if key == "groq":
        # Note: Groq Whisper is request-based (REST), not continuous WebSocket streaming.
        groq_lang = (
            _primary_language_code(supported_languages, language_override).split("-")[0]
        )
        return groq.STT(
            model=model or "whisper-large-v3-turbo",
            api_key=api_key,
            language=str(cfg.get("language", groq_lang)),
            detect_language=bool(cfg.get("detect_language", multi_lang)),
        )

    if key == "cartesia":
        return cartesia.STT(api_key=api_key)

    raise ProviderConfigurationError(f"Unsupported STT provider '{provider_key}'")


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
    """Instantiate a TTS adapter while enforcing language compatibility."""
    if not api_key:
        raise ProviderConfigurationError(f"Missing API key for TTS provider '{provider_key}'")

    key = provider_key.strip().lower()
    cfg = extra_config or {}
    indic_requested = _has_indic_language(supported_languages, language_override)
    short_lang = _primary_language_code(supported_languages, language_override).split("-")[0]

    if key == "cartesia":
        kwargs: dict[str, Any] = {
            "api_key": api_key,
            "model": model or "sonic-3",
            "language": str(cfg.get("language", short_lang)),
            "speed": speaking_speed,
        }
        if voice_id and voice_id != "default":
            kwargs["voice"] = voice_id
        return cartesia.TTS(**kwargs)

    if key == "sarvam":
        target_lang = str(
            cfg.get(
                "target_language_code",
                _primary_language_code(supported_languages, language_override),
            )
        ).strip()
        # Sarvam TTS requires explicit target language; 'unknown'/'auto' cannot be synthesized
        if target_lang.lower() in {"unknown", "auto", ""}:
            target_lang = "hi-IN" if indic_requested else "en-IN"

        selected_model = model or "bulbul:v3"

        # Defensive speaker normalization: map legacy v1/v2 voices to v3/v4 equivalents
        legacy_speaker_map = {
            "meera": "kavya",
            "pavithra": "ritu",
            "mahesh": "aditya",
            "arvind": "rohan",
            "amartya": "amit",
            "ananya": "priya",
        }
        raw_speaker = (voice_id or "").strip().lower()
        if raw_speaker in legacy_speaker_map:
            raw_speaker = legacy_speaker_map[raw_speaker]

        # Validate against official Sarvam speaker compatibility list
        valid_speakers = sarvam.models.MODEL_SPEAKER_COMPATIBILITY.get(
            selected_model, {}
        ).get("all", [])

        if valid_speakers and (not raw_speaker or raw_speaker == "default" or raw_speaker not in valid_speakers):
            raw_speaker = "kavya" if "kavya" in valid_speakers else valid_speakers[0]

        kwargs = {
            "target_language_code": target_lang,
            "model": selected_model,
            "pace": speaking_speed,
            "api_key": api_key,
        }
        if raw_speaker:
            kwargs["speaker"] = raw_speaker
        return sarvam.TTS(**kwargs)

    if key == "elevenlabs":
        default_model = "eleven_multilingual_v2" if indic_requested else "eleven_turbo_v2_5"
        kwargs = {
            "api_key": api_key,
            "model": model or default_model,
            "language": str(cfg.get("language", short_lang)),
        }
        if voice_id and voice_id != "default":
            kwargs["voice_id"] = voice_id
        return elevenlabs.TTS(**kwargs)

    if key == "groq":
        if language_override and language_override.lower() in {"hi", "hi-in", "hinglish"}:
            raise ProviderConfigurationError(
                "Groq Orpheus TTS only supports English; "
                "select Cartesia, Sarvam, or ElevenLabs for Hindi/Hinglish agents."
            )
        return groq.TTS(
            model=model or "canopylabs/orpheus-v1-english",
            voice=voice_id if voice_id and voice_id != "default" else "autumn",
            api_key=api_key,
        )

    if key in {"google", "gemini"}:
        return google.TTS(
            api_key=api_key,
            voice_name=voice_id if voice_id and voice_id != "default" else "en-US-Journey-D",
        )

    raise ProviderConfigurationError(f"Unsupported TTS provider '{provider_key}'")


def build_llm(
    *,
    provider_key: str,
    model: str,
    temperature: float,
    api_key: str,
    extra_config: dict[str, Any] | None = None,
) -> Any:
    """Instantiate an LLM adapter with explicit provider selection."""
    if not api_key:
        raise ProviderConfigurationError(f"Missing API key for LLM provider '{provider_key}'")

    key = provider_key.strip().lower()
    _ = extra_config or {}

    if key == "openai":
        return openai.LLM(
            model=model or "gpt-4o-mini",
            api_key=api_key,
            temperature=temperature,
        )
    if key == "groq":
        chosen_model = (model or "openai/gpt-oss-120b").strip()
        if chosen_model in {
            "llama-3.3-70b-versatile",
            "llama-3.1-70b-versatile",
            "llama3-70b-8192",
            "llama3-8b-8192",
        }:
            chosen_model = "openai/gpt-oss-120b"
        return groq.LLM(
            model=chosen_model,
            api_key=api_key,
            temperature=temperature,
        )
    if key in {"google", "gemini"}:
        return google.LLM(
            model=model or "gemini-2.5-flash",
            api_key=api_key,
            temperature=temperature,
        )
    if key == "sarvam":
        return sarvam.LLM(
            model=model or "sarvam-105b-conversations",
            api_key=api_key,
            temperature=temperature,
        )

    raise ProviderConfigurationError(f"Unsupported LLM provider '{provider_key}'")


def build_realtime_model(
    *,
    provider_key: str,
    model: str,
    voice_id: str,
    temperature: float,
    api_key: str,
    instructions: str,
) -> Any:
    """Instantiate a native speech-to-speech RealtimeModel (Gemini Live / OpenAI Realtime)."""
    if not api_key:
        raise ProviderConfigurationError(
            f"Missing API key for Realtime provider '{provider_key}'"
        )

    key = provider_key.strip().lower()
    if key in {"google", "gemini"}:
        kwargs: dict[str, Any] = {
            "model": model or "gemini-2.0-flash-live-001",
            "api_key": api_key,
            "instructions": instructions,
            "temperature": temperature,
        }
        if voice_id and voice_id != "default":
            kwargs["voice"] = voice_id
        return google.realtime.RealtimeModel(**kwargs)

    if key == "openai":
        kwargs = {
            "model": model or "gpt-realtime",
            "api_key": api_key,
            "temperature": temperature,
        }
        if voice_id and voice_id != "default":
            kwargs["voice"] = voice_id
        return openai.realtime.RealtimeModel(**kwargs)

    raise ProviderConfigurationError(f"Unsupported Realtime provider '{provider_key}'")
