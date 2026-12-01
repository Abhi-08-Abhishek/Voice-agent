from __future__ import annotations

import asyncio
import json
import uuid

import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.session import get_db_session
from app.repositories.call_repo import CallRepository
from app.schemas.call import TranscriptSegmentOut

router = APIRouter(prefix="/ws", tags=["Live WebSocket"])


async def _authenticate_ws(
    token: str | None,
    session: AsyncSession,
    settings: Settings,
) -> uuid.UUID | None:
    if not token:
        return None

    from fastapi.security import HTTPAuthorizationCredentials

    from app.api.deps import get_current_user
    from app.core.exceptions import AppError

    try:
        user = await get_current_user(
            HTTPAuthorizationCredentials(scheme="Bearer", credentials=token), session, settings
        )
        return user.organization_id
    except AppError:
        return None


@router.websocket("/calls/{call_id}")
async def stream_call_events(
    websocket: WebSocket,
    call_id: uuid.UUID,
    token: str | None = Query(default=None),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> None:
    """Stream live call transcript segments & stage updates over WebSocket."""
    org_id = await _authenticate_ws(token, session, settings)
    if org_id is None:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    call_repo = CallRepository(session)
    call = await call_repo.get_call(org_id, call_id)
    if not call:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return

    await websocket.accept()
    existing_segments = await call_repo.list_transcripts(org_id, call_id)
    last_seq = existing_segments[-1].sequence_num if existing_segments else 0
    last_status = call.status
    last_stage = call.current_stage
    last_termination_reason = call.termination_reason

    await websocket.send_json(
        {
            "type": "snapshot",
            "call_session_id": str(call_id),
            "status": last_status,
            "current_stage": last_stage,
            "termination_reason": last_termination_reason,
            "segments": [
                TranscriptSegmentOut.model_validate(seg).model_dump(mode="json")
                for seg in existing_segments
            ],
        }
    )

    redis_client: aioredis.Redis | None = None
    pubsub = None
    try:
        redis_client = aioredis.from_url(settings.redis_url, decode_responses=True, protocol=2)
        await redis_client.ping()
        pubsub = redis_client.pubsub()
        await pubsub.subscribe(f"calls:{call_id}:events")
    except Exception:
        if redis_client:
            await redis_client.aclose()
        redis_client = None
        pubsub = None

    try:
        while True:
            if pubsub is not None:
                message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                if message and isinstance(message.get("data"), str):
                    await websocket.send_json(json.loads(message["data"]))
                    continue
            else:
                await asyncio.sleep(1.0)

            # Periodic DB sync catches status/stage/transcript updates cleanly even if Redis misses
            session.expire_all()
            current_call = await call_repo.get_call(org_id, call_id)
            if current_call and (
                current_call.status != last_status
                or current_call.current_stage != last_stage
                or current_call.termination_reason != last_termination_reason
            ):
                last_status = current_call.status
                last_stage = current_call.current_stage
                last_termination_reason = current_call.termination_reason
                await websocket.send_json(
                    {
                        "type": "call_state",
                        "call_session_id": str(call_id),
                        "status": last_status,
                        "current_stage": last_stage,
                        "termination_reason": last_termination_reason,
                    }
                )

            new_segments = await call_repo.list_transcripts(org_id, call_id, after_seq=last_seq)
            for seg in new_segments:
                last_seq = max(last_seq, seg.sequence_num)
                await websocket.send_json(
                    {
                        "type": "transcript_segment",
                        "segment": TranscriptSegmentOut.model_validate(seg).model_dump(mode="json"),
                    }
                )
    except WebSocketDisconnect:
        pass
    finally:
        if pubsub is not None:
            await pubsub.aclose()
        if redis_client is not None:
            await redis_client.aclose()
