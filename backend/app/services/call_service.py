from __future__ import annotations

import json
import uuid

import redis.asyncio as aioredis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import NotFoundError
from app.db.models.call import CallSession, TranscriptSegment
from app.repositories.call_repo import CallRepository
from app.schemas.call import (
    CallAppointmentOut,
    CallOutcomeOut,
    CallQualificationOut,
    CallRecordingOut,
    CallSessionDetailOut,
    CallUsageMetricOut,
    ToolExecutionOut,
    TranscriptSegmentOut,
)
from app.services.storage_service import generate_s3_presigned_get_url


class CallService:
    """Tenant-scoped read and transcript queries for call sessions."""

    def __init__(self, session: AsyncSession, settings: Settings | None = None) -> None:
        self._repo = CallRepository(session)
        self._settings = settings

    def _serialize_recording(self, rec: object | None) -> CallRecordingOut | None:
        if rec is None:
            return None
        out = CallRecordingOut.model_validate(rec)
        if self._settings is not None:
            out.playback_url = generate_s3_presigned_get_url(
                bucket=out.storage_bucket,
                storage_key=out.storage_key,
                region=self._settings.s3_region,
                access_key=self._settings.s3_access_key,
                secret_key=self._settings.s3_secret_key,
                endpoint_url=self._settings.s3_endpoint_url,
                expires_seconds=self._settings.s3_presign_expires_seconds,
            )
        return out

    async def list_calls(
        self,
        organization_id: uuid.UUID,
        *,
        status: str | None = None,
        direction: str | None = None,
        agent_id: uuid.UUID | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[CallSession], int, int]:
        return await self._repo.list_calls(
            organization_id,
            status=status,
            direction=direction,
            agent_id=agent_id,
            page=page,
            page_size=page_size,
        )

    async def list_active_calls(
        self, organization_id: uuid.UUID, *, agent_id: uuid.UUID | None = None
    ) -> list[CallSession]:
        return await self._repo.list_active_calls(organization_id, agent_id=agent_id)

    async def get_call_detail(
        self, organization_id: uuid.UUID, call_id: uuid.UUID
    ) -> CallSessionDetailOut:
        call = await self._repo.get_call(organization_id, call_id)
        if not call:
            raise NotFoundError("Call session not found")

        transcripts = await self._repo.list_transcripts(organization_id, call_id)
        outcome = await self._repo.get_outcome(organization_id, call_id)
        qualification = await self._repo.get_qualification(organization_id, call_id)
        usage = await self._repo.get_usage(organization_id, call_id)
        recording = await self._repo.get_recording(organization_id, call_id)
        tool_executions = await self._repo.list_tool_executions(organization_id, call_id)
        appointments, _, _ = await self._repo.list_appointments(
            organization_id, call_session_id=call_id, page=1, page_size=20
        )

        return CallSessionDetailOut.model_validate(
            {
                **call.__dict__,
                "transcripts": [
                    TranscriptSegmentOut.model_validate(seg) for seg in transcripts
                ],
                "outcome": CallOutcomeOut.model_validate(outcome) if outcome else None,
                "qualification": (
                    CallQualificationOut.model_validate(qualification)
                    if qualification
                    else None
                ),
                "usage": CallUsageMetricOut.model_validate(usage) if usage else None,
                "recording": self._serialize_recording(recording),
                "tool_executions": [
                    ToolExecutionOut.model_validate(te) for te in tool_executions
                ],
                "appointments": [
                    CallAppointmentOut.model_validate(appt) for appt in appointments
                ],
            }
        )

    async def get_recording(
        self, organization_id: uuid.UUID, call_id: uuid.UUID
    ) -> CallRecordingOut:
        call = await self._repo.get_call(organization_id, call_id)
        if not call:
            raise NotFoundError("Call session not found")
        rec = await self._repo.get_recording(organization_id, call_id)
        if not rec:
            raise NotFoundError("Call recording not found")
        out = self._serialize_recording(rec)
        assert out is not None
        return out

    async def list_transcript(
        self, organization_id: uuid.UUID, call_id: uuid.UUID
    ) -> list[TranscriptSegment]:
        call = await self._repo.get_call(organization_id, call_id)
        if not call:
            raise NotFoundError("Call session not found")
        return await self._repo.list_transcripts(organization_id, call_id)

    async def send_whisper(
        self, organization_id: uuid.UUID, call_id: uuid.UUID, guidance: str
    ) -> bool:
        """Inject real-time whisper guidance into the active voice agent's LLM context via Redis."""
        call = await self._repo.get_call(organization_id, call_id)
        if not call:
            raise NotFoundError("Call session not found")
        if not self._settings or not self._settings.redis_url:
            return False
        client = aioredis.from_url(self._settings.redis_url, decode_responses=True)
        try:
            payload = json.dumps({"action": "whisper", "guidance": guidance})
            await client.publish(f"call_control:{call_id}", payload)
            return True
        finally:
            await client.aclose()

    async def takeover_call(
        self, organization_id: uuid.UUID, call_id: uuid.UUID, supervisor_name: str
    ) -> bool:
        """Request immediate human supervisor takeover, muting the AI agent."""
        call = await self._repo.get_call(organization_id, call_id)
        if not call:
            raise NotFoundError("Call session not found")
        if not self._settings or not self._settings.redis_url:
            return False
        client = aioredis.from_url(self._settings.redis_url, decode_responses=True)
        try:
            payload = json.dumps({"action": "takeover", "supervisor_name": supervisor_name})
            await client.publish(f"call_control:{call_id}", payload)
            return True
        finally:
            await client.aclose()
