from __future__ import annotations

import contextlib
import json
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Request
from livekit import api
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_livekit_gateway
from app.core.config import Settings, get_settings
from app.core.exceptions import ForbiddenError, ValidationDomainError
from app.core.security import SecretCipher
from app.db.session import get_db_session
from app.repositories.call_repo import CallRepository
from app.repositories.provider_repo import ProviderRepository
from app.services.campaign_service import CampaignService
from app.services.telephony_service import (
    LiveKitGateway,
    TelephonyService,
    publish_live_call_event,
    verify_twilio_signature,
)

router = APIRouter(prefix="/webhooks", tags=["Webhooks"])

_TWILIO_STATUS_MAP = {
    "queued": "initiated",
    "initiated": "initiated",
    "ringing": "ringing",
    "in-progress": "in_progress",
    "answered": "in_progress",
    "completed": "completed",
    "busy": "busy",
    "no-answer": "no_answer",
    "failed": "failed",
    "canceled": "failed",
}


_AMD_MACHINE_RESULTS = {
    "machine_start",
    "machine_end_beep",
    "machine_end_silence",
    "machine_end_other",
    "fax",
}


@router.post("/twilio")
async def handle_twilio_webhook(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    gateway: LiveKitGateway = Depends(get_livekit_gateway),
) -> dict[str, Any]:
    """Receive signed Twilio call status callbacks and update matching CallSessions."""
    form = await request.form()
    params = {k: str(v) for k, v in form.items()}
    call_sid = params.get("CallSid", "").strip() or None
    sip_call_id = params.get("SipCallId", "").strip() or None
    raw_status = params.get("CallStatus", "").strip().lower()
    to_number = params.get("To", "").strip() or None
    from_number = params.get("From", "").strip() or None

    call_repo = CallRepository(session)
    provider_repo = ProviderRepository(session)
    call_session = await call_repo.get_call_by_twilio_or_sip_for_webhook(
        twilio_call_sid=call_sid,
        sip_call_id=sip_call_id,
    )

    trunk = None
    if call_session and call_session.telephony_trunk_id:
        trunk = await provider_repo.get_trunk(
            call_session.organization_id, call_session.telephony_trunk_id
        )
    elif to_number:
        trunk = await provider_repo.find_trunk_for_inbound_webhook(called_number=to_number)
    elif from_number:
        trunk = await provider_repo.find_trunk_for_inbound_webhook(called_number=from_number)

    if settings.twilio_webhook_auth_verify:
        auth_token = settings.twilio_auth_token
        if trunk is not None:
            creds = SecretCipher(settings.encryption_key).decrypt_dict(trunk.encrypted_auth_json)
            auth_token = str(creds.get("twilio_auth_token") or auth_token)
        sig = request.headers.get("X-Twilio-Signature")
        if not verify_twilio_signature(
            request_url=str(request.url),
            form_params=params,
            signature_header=sig,
            auth_token=auth_token,
        ):
            raise ForbiddenError("Invalid Twilio webhook signature")

    if not call_session:
        return {"status": "ignored", "reason": "matching_call_session_not_found"}

    if call_session.termination_reason in {"data_erased", "data_expired"}:
        return {"status": "ignored", "reason": "session_erased"}
    if call_sid and not call_session.twilio_call_sid:
        call_session.twilio_call_sid = call_sid
    if sip_call_id and not call_session.sip_call_id:
        call_session.sip_call_id = sip_call_id

    mapped_status = _TWILIO_STATUS_MAP.get(raw_status)
    if call_session.status in {"completed", "transferred", "failed", "busy", "no_answer"}:
        return {"status": "ignored", "reason": "session_already_terminal"}
    answered_by = params.get("AnsweredBy", "").strip().lower()
    is_amd_machine = answered_by in _AMD_MACHINE_RESULTS
    now = datetime.now(UTC)

    if is_amd_machine:
        call_session.status = "no_answer"
        call_session.termination_reason = f"amd_{answered_by}"
        call_session.ended_at = call_session.ended_at or now
        with contextlib.suppress(Exception):
            await gateway.delete_room(call_session.livekit_room_name)
        await CampaignService.reconcile_call_to_campaign(
            session, call_session, is_voicemail_amd=True, now_utc=now
        )
    elif mapped_status and not (call_session.termination_reason or "").startswith("amd_"):
        call_session.status = mapped_status
        if mapped_status == "in_progress" and call_session.answered_at is None:
            call_session.answered_at = now
        if mapped_status in {"completed", "failed", "busy", "no_answer"}:
            call_session.ended_at = call_session.ended_at or now
            if mapped_status != "completed" and not call_session.termination_reason:
                call_session.termination_reason = f"twilio_{mapped_status}"
            duration_raw = params.get("CallDuration")
            if duration_raw and duration_raw.isdigit():
                call_session.duration_seconds = int(duration_raw)
            await CampaignService.reconcile_call_to_campaign(
                session, call_session, is_voicemail_amd=False, now_utc=now
            )

    await session.commit()
    await publish_live_call_event(
        settings.redis_url,
        call_session.id,
        {
            "type": "call_state",
            "call_session_id": str(call_session.id),
            "status": call_session.status,
            "current_stage": call_session.current_stage,
        },
    )
    return {"status": "processed", "call_session_id": str(call_session.id)}


@router.post("/livekit")
async def handle_livekit_webhook(
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Receive LiveKit room, SIP participant, and Egress lifecycle webhooks."""
    raw_bytes = await request.body()
    raw_text = raw_bytes.decode("utf-8")

    payload: dict[str, Any]
    if settings.livekit_webhook_auth_verify:
        auth_header = request.headers.get("Authorization", "")
        if not settings.livekit_api_key or not settings.livekit_api_secret or not auth_header:
            raise ForbiddenError("Missing LiveKit webhook authorization credentials")
        try:
            receiver = api.WebhookReceiver(
                api.TokenVerifier(settings.livekit_api_key, settings.livekit_api_secret)
            )
            event_proto = receiver.receive(raw_text, auth_header)
            from google.protobuf.json_format import MessageToDict

            payload = MessageToDict(event_proto, preserving_proto_field_name=True)
        except Exception as exc:
            raise ForbiddenError(f"Invalid LiveKit webhook signature: {exc}") from exc
    else:
        try:
            payload = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            raise ValidationDomainError("Malformed JSON webhook body") from exc

    event_type = str(payload.get("event", ""))
    room_obj = payload.get("room") or {}
    room_name = str(room_obj.get("name", ""))
    call_repo = CallRepository(session)
    now = datetime.now(UTC)

    if event_type == "participant_joined" and room_name:
        participant = payload.get("participant") or {}
        kind = participant.get("kind")
        attrs = participant.get("attributes") or {}
        is_sip = kind in {3, "PARTICIPANT_KIND_SIP", "SIP"} or any(
            k.startswith("sip.") for k in attrs
        )
        call_session = await call_repo.get_call_by_room_for_webhook(room_name)

        if call_session is None and is_sip:
            lk_trunk_id = attrs.get("sip.trunkID")
            called_num = attrs.get("sip.trunkPhoneNumber")
            caller_num = attrs.get("sip.phoneNumber")
            sip_call_id = attrs.get("sip.callID")

            call_session = await TelephonyService(session, settings).resolve_inbound_session(
                room_name=room_name,
                sip_trunk_id=lk_trunk_id,
                called_number=called_num,
                caller_phone=caller_num,
                sip_call_id=sip_call_id,
            )
            if call_session:
                call_session.status = "in_progress"
                call_session.answered_at = now
                await session.commit()
                return {"status": "inbound_created", "call_session_id": str(call_session.id)}
        elif call_session is not None and is_sip:
            if attrs.get("sip.callID") and not call_session.sip_call_id:
                call_session.sip_call_id = str(attrs["sip.callID"])
            if call_session.status in {"initiated", "ringing"}:
                call_session.status = "in_progress"
                call_session.answered_at = call_session.answered_at or now
            await session.commit()

    elif event_type == "room_finished" and room_name:
        call_session = await call_repo.get_call_by_room_for_webhook(room_name)
        if call_session and call_session.status in {"initiated", "ringing", "in_progress"}:
            call_session.status = "completed"
            call_session.ended_at = call_session.ended_at or now
            call_session.termination_reason = call_session.termination_reason or str(
                payload.get("room_end_reason") or "room_finished"
            )
            if call_session.answered_at:
                ans = (
                    call_session.answered_at.replace(tzinfo=UTC)
                    if call_session.answered_at.tzinfo is None
                    else call_session.answered_at
                )
                call_session.duration_seconds = max(
                    int((call_session.ended_at - ans).total_seconds()), 0
                )
            await CampaignService.reconcile_call_to_campaign(
                session, call_session, is_voicemail_amd=False, now_utc=now
            )
            await session.commit()
            await publish_live_call_event(
                settings.redis_url,
                call_session.id,
                {
                    "type": "call_state",
                    "call_session_id": str(call_session.id),
                    "status": call_session.status,
                    "current_stage": call_session.current_stage,
                },
            )

    elif event_type in {"egress_ended", "egress_updated"}:
        egress_info = payload.get("egress_info") or {}
        egress_id = str(egress_info.get("egress_id", ""))
        if egress_id:
            rec = await call_repo.get_recording_by_egress_for_webhook(egress_id)
            if rec:
                file_results = egress_info.get("file_results") or []
                if file_results:
                    first = file_results[0]
                    dur = first.get("duration")
                    if dur:
                        # LiveKit egress duration is nanoseconds in proto
                        rec.duration_seconds = int(dur) // 1_000_000_000
                    size = first.get("size")
                    if size:
                        rec.size_bytes = int(size)
                await session.commit()

    return {"status": "processed", "event": event_type}
