from __future__ import annotations

import hashlib
import uuid
from datetime import UTC, datetime, timedelta

import redis.asyncio as redis
from fastapi import HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import NotFoundError, UnauthorizedError
from app.core.security import create_token, decode_token
from app.db.models.agent import Agent
from app.db.models.call import CallSession
from app.db.models.identity import Organization

_COUNT_REQUEST = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return count
"""


async def enforce_widget_limits(request: Request, agent: Agent, settings: Settings) -> None:
    host = request.client.host if request.client else "unknown"
    client_hash = hashlib.sha256(host.encode()).hexdigest()
    minute = int(datetime.now(UTC).timestamp()) // 60
    day = datetime.now(UTC).date().isoformat()
    client = redis.from_url(settings.redis_url)
    try:
        per_client = await client.eval(
            _COUNT_REQUEST, 1, f"widget:rate:{agent.id}:{client_hash}:{minute}", 120
        )
        per_tenant = await client.eval(
            _COUNT_REQUEST, 1, f"widget:daily:{agent.organization_id}:{day}", 172800
        )
        if per_client > settings.widget_requests_per_minute:
            raise HTTPException(429, "Too many requests. Please try again shortly.")
        if per_tenant > settings.widget_tenant_daily_requests:
            raise HTTPException(429, "This workspace has reached its daily widget limit.")
    except redis.RedisError as exc:
        raise HTTPException(503, "Widget usage limits are temporarily unavailable") from exc
    finally:
        await client.aclose()


def create_visitor_token(agent: Agent, settings: Settings) -> str:
    return create_token(
        subject=str(uuid.uuid4()),
        organization_id=str(agent.organization_id),
        role=str(agent.id),
        token_type="widget",
        secret_key=settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
        issuer=settings.jwt_issuer,
        expires_delta=timedelta(minutes=settings.widget_session_minutes),
    )


def visitor_identity(request: Request, agent: Agent, settings: Settings) -> uuid.UUID:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise UnauthorizedError("A widget session is required")
    claims = decode_token(
        token,
        secret_key=settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
        issuer=settings.jwt_issuer,
        expected_type="widget",
    )
    if claims["org_id"] != str(agent.organization_id) or claims["role"] != str(agent.id):
        raise UnauthorizedError("This session belongs to a different widget")
    try:
        return uuid.UUID(claims["sub"])
    except ValueError as exc:
        raise UnauthorizedError("Invalid widget session") from exc


async def get_visitor_call(
    session: AsyncSession, agent: Agent, visitor_id: uuid.UUID, call_id: uuid.UUID, direction: str
) -> CallSession:
    call = await session.scalar(
        select(CallSession).where(
            CallSession.id == call_id,
            CallSession.organization_id == agent.organization_id,
            CallSession.agent_id == agent.id,
            CallSession.direction == direction,
            CallSession.livekit_room_name.startswith(f"widget-{visitor_id.hex}-"),
        )
    )
    if call is None:
        raise NotFoundError("Conversation not found for this visitor session")
    return call


async def reserve_widget_voice_capacity(
    session: AsyncSession, agent: Agent, settings: Settings
) -> None:
    await session.execute(
        select(Organization.id).where(Organization.id == agent.organization_id).with_for_update()
    )
    active = await session.scalar(
        select(func.count())
        .select_from(CallSession)
        .where(
            CallSession.organization_id == agent.organization_id,
            CallSession.direction == "web_voice",
            CallSession.status.in_(["initiated", "ringing", "in_progress"]),
        )
    )
    if active >= settings.widget_max_active_voice_sessions:
        raise HTTPException(429, "All voice sessions are busy. Please try again shortly.")
