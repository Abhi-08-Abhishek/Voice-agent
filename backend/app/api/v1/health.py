from __future__ import annotations

import contextlib
from typing import Any

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, Response, status
from fastapi.responses import PlainTextResponse
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.metrics import metrics_registry
from app.db.models.call import CallJob, CallSession
from app.db.models.crm import Campaign
from app.db.session import get_db_session
from app.schemas.common import HealthResponse

router = APIRouter(tags=["Health & Operations"])


@router.get("/health", response_model=HealthResponse, status_code=status.HTTP_200_OK)
async def health_check(
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> HealthResponse:
    """Verify API readiness and async database connectivity."""
    await session.execute(text("SELECT 1"))
    return HealthResponse(
        status="ok",
        environment=settings.app_env,
        database="connected",
    )


@router.get("/health/live", status_code=status.HTTP_200_OK)
async def liveness_check(settings: Settings = Depends(get_settings)) -> dict[str, str]:
    """Lightweight process liveness probe for container orchestrators."""
    return {"status": "alive", "environment": settings.app_env}


@router.get("/health/ready")
async def readiness_check(
    response: Response,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Check DB and optional Redis connectivity before accepting load-balanced traffic."""
    db_status = "connected"
    try:
        await session.execute(text("SELECT 1"))
    except Exception:
        db_status = "error"

    redis_status = "disabled"
    if settings.arq_enabled or settings.app_env in {"staging", "production"}:
        client: aioredis.Redis | None = None
        try:
            client = aioredis.from_url(settings.redis_url, socket_connect_timeout=1.5)
            await client.ping()
            redis_status = "connected"
        except Exception:
            redis_status = "unreachable"
        finally:
            if client is not None:
                with contextlib.suppress(Exception):
                    await client.aclose()

    ready = db_status == "connected" and (
        redis_status in {"connected", "disabled"}
        or settings.app_env not in {"staging", "production"}
    )
    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {
        "status": "ready" if ready else "degraded",
        "environment": settings.app_env,
        "database": db_status,
        "redis": redis_status,
    }


@router.get("/metrics", response_class=PlainTextResponse)
async def prometheus_metrics(
    session: AsyncSession = Depends(get_db_session),
) -> PlainTextResponse:
    """Expose Prometheus 0.0.4 metrics for API latency and live telephony gauges."""
    active_calls = int(
        (
            await session.execute(
                select(func.count(CallSession.id)).where(
                    CallSession.status.in_(["initiated", "ringing", "in_progress"])
                )
            )
        ).scalar_one()
        or 0
    )
    running_campaigns = int(
        (
            await session.execute(
                select(func.count(Campaign.id)).where(Campaign.status == "running")
            )
        ).scalar_one()
        or 0
    )
    pending_jobs = int(
        (
            await session.execute(
                select(func.count(CallJob.id)).where(
                    CallJob.status.in_(["queued", "dispatching"])
                )
            )
        ).scalar_one()
        or 0
    )
    body = metrics_registry.render_prometheus(
        active_calls=active_calls,
        running_campaigns=running_campaigns,
        pending_call_jobs=pending_jobs,
    )
    return PlainTextResponse(body, media_type="text/plain; version=0.0.4; charset=utf-8")
