from __future__ import annotations

import structlog
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from app.config import WorkerSettings

logger = structlog.get_logger(__name__)
_telemetry_initialized = False


def configure_telemetry(settings: WorkerSettings) -> None:
    """Register OpenTelemetry TracerProvider with Langfuse when keys are configured."""
    global _telemetry_initialized
    if _telemetry_initialized:
        return
    _telemetry_initialized = True

    if not settings.langfuse_public_key or not settings.langfuse_secret_key:
        logger.info("telemetry.langfuse_skipped", reason="missing_langfuse_keys")
        return

    try:
        from langfuse.otel import LangfuseSpanProcessor

        provider = TracerProvider()
        provider.add_span_processor(BatchSpanProcessor(LangfuseSpanProcessor()))
        trace.set_tracer_provider(provider)
        logger.info("telemetry.langfuse_enabled", host=settings.langfuse_host)
    except Exception as exc:
        logger.warning("telemetry.langfuse_init_failed", error=str(exc))
