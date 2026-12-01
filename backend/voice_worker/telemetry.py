from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any

import structlog
from livekit.agents.telemetry import set_tracer_provider as lk_set_tracer_provider
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider

from voice_worker.config import WorkerSettings

if TYPE_CHECKING:
    from voice_worker.loader import AgentRuntimeProfile

logger = structlog.get_logger(__name__)
_telemetry_initialized = False
_langfuse_client: Any = None


def _should_export_span(span: Any) -> bool:
    """Export Langfuse, GenAI, and LiveKit Agents voice pipeline spans."""
    scope_name = str(getattr(getattr(span, "instrumentation_scope", None), "name", "") or "")
    if scope_name.startswith("livekit"):
        return True
    try:
        from langfuse import is_default_export_span

        return bool(is_default_export_span(span))
    except Exception:
        return True


def configure_telemetry(settings: WorkerSettings) -> Any:
    """Register OpenTelemetry + LiveKit TracerProvider with Langfuse when keys are configured."""
    global _telemetry_initialized, _langfuse_client
    if _telemetry_initialized:
        return _langfuse_client
    _telemetry_initialized = True

    if not settings.langfuse_public_key or not settings.langfuse_secret_key:
        logger.info("telemetry.langfuse_skipped", reason="missing_langfuse_keys")
        return None

    try:
        from langfuse import Langfuse

        provider = TracerProvider()
        client = Langfuse(
            public_key=settings.langfuse_public_key,
            secret_key=settings.langfuse_secret_key,
            base_url=settings.langfuse_host,
            tracer_provider=provider,
            should_export_span=_should_export_span,
        )
        trace.set_tracer_provider(provider)
        lk_set_tracer_provider(provider)
        _langfuse_client = client
        logger.info("telemetry.langfuse_enabled", base_url=settings.langfuse_host)
        return client
    except Exception as exc:
        logger.warning("telemetry.langfuse_init_failed", error=str(exc))
        return None


def flush_telemetry() -> None:
    """Flush queued Langfuse OTel spans cleanly at session teardown."""
    if _langfuse_client is not None:
        with contextlib.suppress(Exception):
            _langfuse_client.flush()


def _percentile(sorted_values: list[int], q: float) -> int | None:
    if not sorted_values:
        return None
    idx = min(max(int((len(sorted_values) - 1) * q), 0), len(sorted_values) - 1)
    return sorted_values[idx]


def extract_usage_summary(
    profile: AgentRuntimeProfile,
    session: Any,
    *,
    duration_seconds: int,
    turn_latencies_ms: list[int] | None = None,
) -> dict[str, Any]:
    """Aggregate usage telemetry exposed by LiveKit AgentSessionUsage & turn latencies."""
    stt_seconds = 0.0
    llm_in = 0
    llm_out = 0
    tts_chars = 0

    usage_obj = getattr(session, "usage", None)
    for item in getattr(usage_obj, "model_usage", []) or []:
        cls_name = type(item).__name__.lower()
        if "stt" in cls_name:
            stt_seconds += float(getattr(item, "audio_duration", 0.0) or 0.0)
        elif "tts" in cls_name:
            tts_chars += int(getattr(item, "characters_count", 0) or 0)
        elif "llm" in cls_name:
            llm_in += int(getattr(item, "input_tokens", 0) or 0)
            llm_out += int(getattr(item, "output_tokens", 0) or 0)

    sip_minutes = (
        round(max(duration_seconds, 0) / 60.0, 4)
        if profile.call_direction in {"inbound", "outbound"}
        else 0.0
    )
    lat_sorted = sorted(int(x) for x in (turn_latencies_ms or []) if x >= 0)

    return {
        "stt_provider": profile.stt_provider_key,
        "stt_seconds": round(stt_seconds, 2),
        "llm_provider": profile.llm_provider_key,
        "llm_model": profile.llm_model,
        "llm_input_tokens": llm_in,
        "llm_output_tokens": llm_out,
        "tts_provider": profile.tts_provider_key,
        "tts_characters": tts_chars,
        "sip_minutes": sip_minutes,
        "p50_turn_latency_ms": _percentile(lat_sorted, 0.50),
        "p95_turn_latency_ms": _percentile(lat_sorted, 0.95),
        "measured_cost_usd": None,
        "cost_is_estimated": True,
    }
