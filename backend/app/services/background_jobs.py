from __future__ import annotations

from arq import create_pool
from arq.connections import RedisSettings

from app.core.config import Settings
from app.core.exceptions import AppError


async def enqueue_job(settings: Settings, function: str, *args: str, job_id: str) -> None:
    if not settings.arq_enabled:
        raise AppError("Enable ARQ and start the background worker", status_code=503)
    pool = None
    try:
        pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
        await pool.enqueue_job(function, *args, _job_id=job_id)
    except Exception as exc:
        raise AppError(
            "The background queue is unavailable; retry this operation", status_code=503
        ) from exc
    finally:
        if pool:
            await pool.aclose()


async def require_background_worker(settings: Settings) -> None:
    if not settings.arq_enabled:
        raise AppError(
            "Automatic campaigns require ARQ_ENABLED=true and a running worker", status_code=503
        )
    pool = None
    try:
        pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
        if not await pool.exists("workers:arq:heartbeat"):
            raise AppError(
                "The campaign worker is offline. Start it before starting a campaign.",
                status_code=503,
            )
    except AppError:
        raise
    except Exception as exc:
        raise AppError("The campaign worker cannot be reached", status_code=503) from exc
    finally:
        if pool:
            await pool.aclose()
