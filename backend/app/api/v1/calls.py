from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_livekit_gateway, require_roles
from app.core.config import Settings, get_settings
from app.core.exceptions import NotFoundError
from app.db.models.identity import User
from app.db.session import get_db_session
from app.repositories.call_repo import CallRepository
from app.schemas.call import (
    CallAppointmentOut,
    CallAppointmentUpdate,
    CallRecordingOut,
    CallSessionDetailOut,
    CallSessionOut,
    SupervisorActionOut,
    TranscriptSegmentOut,
    WhisperRequest,
)
from app.schemas.common import PaginatedResponse, PaginationMeta
from app.schemas.telephony import (
    CallTransferOut,
    CallTransferRequest,
    OutboundCallOut,
    OutboundCallRequest,
)
from app.services.call_service import CallService
from app.services.qa_service import CallQAService
from app.services.telephony_service import LiveKitGateway, TelephonyService

router = APIRouter(prefix="/calls", tags=["Calls"])


@router.get("/live", response_model=list[CallSessionOut])
async def list_live_calls(
    agent_id: uuid.UUID | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[CallSessionOut]:
    """List currently active call sessions (optionally filtered by agent)."""
    service = CallService(session)
    items = await service.list_active_calls(current_user.organization_id, agent_id=agent_id)
    return [CallSessionOut.model_validate(item) for item in items]


@router.post("/outbound", response_model=OutboundCallOut, status_code=status.HTTP_201_CREATED)
async def initiate_outbound_call(
    payload: OutboundCallRequest,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    gateway: LiveKitGateway = Depends(get_livekit_gateway),
) -> OutboundCallOut:
    """Validate compliance gate and place a compliant outbound SIP call via Twilio/LiveKit."""
    service = TelephonyService(session, settings, gateway=gateway)
    return await service.initiate_outbound_call(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        payload=payload,
    )


@router.get("/appointments", response_model=PaginatedResponse[CallAppointmentOut])
async def list_appointments(
    call_id: uuid.UUID | None = Query(default=None),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    deduplicate: bool = Query(default=True),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[CallAppointmentOut]:
    """List scheduled appointments and demos booked during calls."""
    repo = CallRepository(session)
    items, total, total_pages = await repo.list_appointments(
        current_user.organization_id,
        call_session_id=call_id,
        start_date=start_date,
        end_date=end_date,
        status_filter=status_filter,
        deduplicate=deduplicate,
        page=page,
        page_size=page_size,
    )
    return PaginatedResponse(
        items=[CallAppointmentOut.model_validate(item) for item in items],
        meta=PaginationMeta(
            page=page,
            page_size=page_size,
            total=total,
            total_pages=total_pages,
        ),
    )


@router.patch("/appointments/{appointment_id}", response_model=CallAppointmentOut)
async def update_appointment(
    appointment_id: uuid.UUID,
    payload: CallAppointmentUpdate,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
) -> CallAppointmentOut:
    """Update status, schedule time, or notes for a booked appointment."""
    repo = CallRepository(session)
    appt = await repo.get_appointment(current_user.organization_id, appointment_id)
    if appt is None:
        raise NotFoundError("Appointment not found")
    if payload.status is not None:
        appt.status = payload.status
    if payload.scheduled_start is not None:
        appt.scheduled_start = payload.scheduled_start
    if payload.scheduled_end is not None:
        appt.scheduled_end = payload.scheduled_end
    if payload.notes is not None:
        appt.notes = payload.notes.strip() or None
    await session.commit()
    await session.refresh(appt)
    return CallAppointmentOut.model_validate(appt)


@router.delete("/appointments/{appointment_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_appointment(
    appointment_id: uuid.UUID,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
) -> None:
    """Delete a duplicate or cancelled appointment entry."""
    repo = CallRepository(session)
    deleted = await repo.delete_appointment(current_user.organization_id, appointment_id)
    if not deleted:
        raise NotFoundError("Appointment not found")
    await session.commit()


@router.get("", response_model=PaginatedResponse[CallSessionOut])
async def list_calls(
    status_filter: str | None = Query(default=None, alias="status"),
    direction: str | None = Query(default=None),
    agent_id: uuid.UUID | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[CallSessionOut]:
    """List call sessions belonging to the authenticated organization."""
    service = CallService(session)
    items, total, total_pages = await service.list_calls(
        current_user.organization_id,
        status=status_filter,
        direction=direction,
        agent_id=agent_id,
        page=page,
        page_size=page_size,
    )
    return PaginatedResponse(
        items=[CallSessionOut.model_validate(item) for item in items],
        meta=PaginationMeta(page=page, page_size=page_size, total=total, total_pages=total_pages),
    )


@router.get("/{call_id}", response_model=CallSessionDetailOut)
async def get_call_detail(
    call_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> CallSessionDetailOut:
    """Retrieve a call session along with transcripts, outcome, qualification, recording & usage."""
    service = CallService(session, settings=settings)
    return await service.get_call_detail(current_user.organization_id, call_id)


@router.get("/{call_id}/transcript", response_model=list[TranscriptSegmentOut])
async def get_call_transcript(
    call_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[TranscriptSegmentOut]:
    """Retrieve ordered transcript segments for a call session."""
    service = CallService(session)
    segments = await service.list_transcript(current_user.organization_id, call_id)
    return [TranscriptSegmentOut.model_validate(seg) for seg in segments]


@router.get("/{call_id}/recording", response_model=CallRecordingOut)
async def get_call_recording(
    call_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> CallRecordingOut:
    """Retrieve LiveKit Egress call recording metadata and a signed playback URL."""
    service = CallService(session, settings=settings)
    return await service.get_recording(current_user.organization_id, call_id)


@router.post("/{call_id}/transfer", response_model=CallTransferOut)
async def transfer_call(
    call_id: uuid.UUID,
    payload: CallTransferRequest,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    gateway: LiveKitGateway = Depends(get_livekit_gateway),
) -> CallTransferOut:
    """Trigger Cold SIP Transfer or Warm WebRTC Operator Takeover on an active call."""
    service = TelephonyService(session, settings, gateway=gateway)
    return await service.transfer_call(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        call_id=call_id,
        payload=payload,
    )


@router.post("/{call_id}/terminate", response_model=CallSessionOut)
async def terminate_call(
    call_id: uuid.UUID,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    gateway: LiveKitGateway = Depends(get_livekit_gateway),
) -> CallSessionOut:
    """Gracefully terminate an active call session."""
    service = TelephonyService(session, settings, gateway=gateway)
    call = await service.terminate_call(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        call_id=call_id,
    )
    return CallSessionOut.model_validate(call)


@router.delete("/{call_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_call(
    call_id: uuid.UUID,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    gateway: LiveKitGateway = Depends(get_livekit_gateway),
) -> None:
    """Delete a call session and close any lingering LiveKit room."""
    service = TelephonyService(session, settings, gateway=gateway)
    await service.delete_call_session(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        call_id=call_id,
    )


@router.post("/{call_id}/whisper", response_model=SupervisorActionOut)
async def whisper_to_agent(
    call_id: uuid.UUID,
    payload: WhisperRequest,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> SupervisorActionOut:
    """Inject real-time private coaching/guidance into the active AI agent during a live call."""
    service = CallService(session, settings=settings)
    ok = await service.send_whisper(
        current_user.organization_id,
        call_id=call_id,
        guidance=payload.guidance,
    )
    return SupervisorActionOut(
        success=ok,
        action="whisper",
        call_id=call_id,
        message="Whisper guidance delivered to voice agent" if ok else "Failed to deliver whisper",
    )


@router.post("/{call_id}/takeover", response_model=SupervisorActionOut)
async def takeover_call(
    call_id: uuid.UUID,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> SupervisorActionOut:
    """Mute the AI agent and hand the active call to the human supervisor."""
    service = CallService(session, settings=settings)
    supervisor_name = getattr(current_user, "full_name", None) or "Human Supervisor"
    ok = await service.takeover_call(
        current_user.organization_id,
        call_id=call_id,
        supervisor_name=supervisor_name,
    )
    return SupervisorActionOut(
        success=ok,
        action="takeover",
        call_id=call_id,
        message="Supervisor takeover signal transmitted; AI agent is stepping down"
        if ok
        else "Failed to transmit takeover signal",
    )


@router.post("/{call_id}/evaluate", response_model=dict[str, Any])
async def evaluate_call_qa(
    call_id: uuid.UUID,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Execute automated LLM-as-a-Judge QA evaluation on a completed call session."""
    service = CallQAService(session, settings)
    return await service.evaluate_call_session(
        current_user.organization_id,
        call_id=call_id,
    )
