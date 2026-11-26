from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.call import (
    CallAppointment,
    CallOutcome,
    CallQualification,
    CallRecording,
    CallSession,
    CallUsageMetric,
    ToolExecution,
    TranscriptSegment,
)
from app.repositories.base import paginate_select


class CallRepository:
    """Tenant-scoped data access for call sessions, transcripts, outcomes, and usage."""

    ACTIVE_STATUSES = ("initiated", "ringing", "in_progress", "transferred")

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def add_call_session(self, call_session: CallSession) -> CallSession:
        self._session.add(call_session)
        return call_session

    def add_recording(self, recording: CallRecording) -> CallRecording:
        self._session.add(recording)
        return recording

    def add_transcript_segment(self, segment: TranscriptSegment) -> TranscriptSegment:
        self._session.add(segment)
        return segment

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
        stmt = (
            select(CallSession)
            .where(CallSession.organization_id == organization_id)
            .order_by(CallSession.started_at.desc())
        )
        if status:
            stmt = stmt.where(CallSession.status == status)
        if direction:
            stmt = stmt.where(CallSession.direction == direction)
        if agent_id:
            stmt = stmt.where(CallSession.agent_id == agent_id)
        return await paginate_select(self._session, stmt, page=page, page_size=page_size)

    async def get_call(
        self, organization_id: uuid.UUID, call_id: uuid.UUID
    ) -> CallSession | None:
        stmt = select(CallSession).where(
            CallSession.id == call_id,
            CallSession.organization_id == organization_id,
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def list_transcripts(
        self,
        organization_id: uuid.UUID,
        call_id: uuid.UUID,
        *,
        after_seq: int = 0,
    ) -> list[TranscriptSegment]:
        stmt = (
            select(TranscriptSegment)
            .where(
                TranscriptSegment.call_session_id == call_id,
                TranscriptSegment.organization_id == organization_id,
                TranscriptSegment.sequence_num > after_seq,
            )
            .order_by(TranscriptSegment.sequence_num.asc())
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def get_outcome(
        self, organization_id: uuid.UUID, call_id: uuid.UUID
    ) -> CallOutcome | None:
        stmt = select(CallOutcome).where(
            CallOutcome.call_session_id == call_id,
            CallOutcome.organization_id == organization_id,
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def get_qualification(
        self, organization_id: uuid.UUID, call_id: uuid.UUID
    ) -> CallQualification | None:
        stmt = select(CallQualification).where(
            CallQualification.call_session_id == call_id,
            CallQualification.organization_id == organization_id,
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def get_usage(
        self, organization_id: uuid.UUID, call_id: uuid.UUID
    ) -> CallUsageMetric | None:
        stmt = select(CallUsageMetric).where(
            CallUsageMetric.call_session_id == call_id,
            CallUsageMetric.organization_id == organization_id,
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def list_tool_executions(
        self, organization_id: uuid.UUID, call_id: uuid.UUID
    ) -> list[ToolExecution]:
        stmt = (
            select(ToolExecution)
            .where(
                ToolExecution.call_session_id == call_id,
                ToolExecution.organization_id == organization_id,
            )
            .order_by(ToolExecution.executed_at.asc())
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def list_active_calls(
        self, organization_id: uuid.UUID, *, agent_id: uuid.UUID | None = None, limit: int = 50
    ) -> list[CallSession]:
        stmt = (
            select(CallSession)
            .where(
                CallSession.organization_id == organization_id,
                CallSession.status.in_(self.ACTIVE_STATUSES),
            )
            .order_by(CallSession.started_at.desc())
        )
        if agent_id:
            stmt = stmt.where(CallSession.agent_id == agent_id)
        stmt = stmt.limit(limit)
        return list((await self._session.execute(stmt)).scalars().all())

    async def count_active_calls_for_trunk(
        self, organization_id: uuid.UUID, trunk_id: uuid.UUID
    ) -> int:
        stmt = select(func.count(CallSession.id)).where(
            CallSession.organization_id == organization_id,
            CallSession.telephony_trunk_id == trunk_id,
            CallSession.status.in_(self.ACTIVE_STATUSES),
        )
        return int((await self._session.execute(stmt)).scalar_one() or 0)

    async def get_recording(
        self, organization_id: uuid.UUID, call_id: uuid.UUID
    ) -> CallRecording | None:
        stmt = select(CallRecording).where(
            CallRecording.call_session_id == call_id,
            CallRecording.organization_id == organization_id,
            CallRecording.deleted_at.is_(None),
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def get_call_by_room_for_webhook(self, room_name: str) -> CallSession | None:
        stmt = select(CallSession).where(CallSession.livekit_room_name == room_name)
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def get_call_by_twilio_or_sip_for_webhook(
        self,
        *,
        twilio_call_sid: str | None = None,
        sip_call_id: str | None = None,
    ) -> CallSession | None:
        if twilio_call_sid:
            stmt = select(CallSession).where(CallSession.twilio_call_sid == twilio_call_sid)
            match = (await self._session.execute(stmt)).scalar_one_or_none()
            if match:
                return match
        if sip_call_id:
            stmt = select(CallSession).where(CallSession.sip_call_id == sip_call_id)
            return (await self._session.execute(stmt)).scalar_one_or_none()
        return None

    async def get_recording_by_egress_for_webhook(self, egress_id: str) -> CallRecording | None:
        stmt = select(CallRecording).where(CallRecording.egress_id == egress_id)
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def next_transcript_sequence(self, organization_id: uuid.UUID, call_id: uuid.UUID) -> int:
        stmt = select(func.max(TranscriptSegment.sequence_num)).where(
            TranscriptSegment.call_session_id == call_id,
            TranscriptSegment.organization_id == organization_id,
        )
        current_max = (await self._session.execute(stmt)).scalar_one()
        return int(current_max or 0) + 1

    def add_appointment(self, appointment: CallAppointment) -> CallAppointment:
        self._session.add(appointment)
        return appointment

    async def list_appointments(
        self,
        organization_id: uuid.UUID,
        *,
        call_session_id: uuid.UUID | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[CallAppointment], int, int]:
        stmt = (
            select(CallAppointment)
            .where(CallAppointment.organization_id == organization_id)
            .order_by(CallAppointment.scheduled_start.desc())
        )
        if call_session_id:
            stmt = stmt.where(CallAppointment.call_session_id == call_session_id)
        return await paginate_select(self._session, stmt, page=page, page_size=page_size)

    async def get_appointment(
        self, organization_id: uuid.UUID, appointment_id: uuid.UUID
    ) -> CallAppointment | None:
        stmt = select(CallAppointment).where(
            CallAppointment.id == appointment_id,
            CallAppointment.organization_id == organization_id,
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()
