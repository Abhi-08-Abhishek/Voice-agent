from __future__ import annotations

import asyncio
import contextlib

import structlog
from livekit import api, rtc
from livekit.protocol import sip as proto_sip

from voice_worker.config import WorkerSettings

logger = structlog.get_logger(__name__)


def is_sip_participant(participant: rtc.RemoteParticipant) -> bool:
    """Return True if a LiveKit remote participant represents a SIP caller."""
    attrs = dict(getattr(participant, "attributes", {}) or {})
    kind = getattr(participant, "kind", None)
    return kind == rtc.ParticipantKind.PARTICIPANT_KIND_SIP or any(
        k.startswith("sip.") for k in attrs
    )


def find_sip_participant(room: rtc.Room) -> tuple[str | None, dict[str, str]]:
    """Locate the first connected SIP participant in the room and its attributes."""
    for participant in room.remote_participants.values():
        if is_sip_participant(participant):
            attrs = dict(getattr(participant, "attributes", {}) or {})
            return str(participant.identity), attrs
    return None, {}


async def wait_for_sip_participant(
    room: rtc.Room, *, wait_seconds: float = 5.0
) -> tuple[str | None, dict[str, str]]:
    """Wait briefly for an inbound SIP participant to join before resolving context."""
    sip_identity, sip_attrs = find_sip_participant(room)
    if sip_identity:
        return sip_identity, sip_attrs

    joined_event = asyncio.Event()

    def _on_participant(participant: rtc.RemoteParticipant) -> None:
        if is_sip_participant(participant):
            joined_event.set()

    room.on("participant_connected", _on_participant)
    with contextlib.suppress(TimeoutError):
        async with asyncio.timeout(wait_seconds):
            await joined_event.wait()
    return find_sip_participant(room)


async def execute_sip_transfer(
    *,
    settings: WorkerSettings,
    room_name: str,
    participant_identity: str,
    target_phone_or_uri: str,
) -> bool:
    """Execute a LiveKit SIP cold transfer to a target phone number or SIP URI."""
    if (
        not settings.livekit_url
        or not settings.livekit_api_key
        or not settings.livekit_api_secret
        or not participant_identity
    ):
        return False

    cleaned = target_phone_or_uri.strip()
    if not cleaned.lower().startswith(("sip:", "tel:")):
        cleaned = f"tel:{cleaned}"

    lk = api.LiveKitAPI(
        url=settings.livekit_internal_url or settings.livekit_url,
        api_key=settings.livekit_api_key,
        api_secret=settings.livekit_api_secret,
    )
    try:
        await lk.sip.transfer_sip_participant(
            proto_sip.TransferSIPParticipantRequest(
                room_name=room_name,
                participant_identity=participant_identity,
                transfer_to=cleaned,
                play_dialtone=True,
            )
        )
        return True
    except Exception as exc:
        logger.warning("worker.sip_transfer_failed", error=str(exc), target=cleaned)
        return False
    finally:
        await lk.aclose()
