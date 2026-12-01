from __future__ import annotations

import base64
import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

import redis.asyncio as aioredis
import structlog
from livekit import api
from livekit.protocol import agent_dispatch as proto_ad
from livekit.protocol import egress as proto_egress
from livekit.protocol import models as proto_models
from livekit.protocol import room as proto_room
from livekit.protocol import sip as proto_sip
from sqlalchemy import case, update
from sqlalchemy.ext.asyncio import AsyncSession

from agent_core.constants import TWILIO_API_BASE
from app.core.config import Settings
from app.core.exceptions import NotFoundError, ValidationDomainError
from app.core.security import SecretCipher
from app.db.models.call import CallRecording, CallSession, TranscriptSegment
from app.db.models.provider import TelephonyTrunk
from app.repositories.agent_repo import AgentRepository
from app.repositories.call_repo import CallRepository
from app.repositories.identity_repo import IdentityRepository
from app.repositories.provider_repo import ProviderRepository
from app.schemas.lead import ComplianceCheckOut
from app.schemas.telephony import (
    CallTransferOut,
    CallTransferRequest,
    OutboundCallOut,
    OutboundCallRequest,
    TrunkSyncOut,
)
from app.services.compliance_service import ComplianceService

logger = structlog.get_logger(__name__)


async def detect_twilio_phone_number(account_sid: str, auth_token: str) -> str | None:
    """Dynamically resolve an account's active phone number directly from Twilio API."""
    import httpx

    async with httpx.AsyncClient() as client:
        try:
            r = await client.get(
                f"{TWILIO_API_BASE}/Accounts/{account_sid}/IncomingPhoneNumbers.json?PageSize=1",
                auth=(account_sid, auth_token),
                timeout=5.0,
            )
            if r.status_code == 200:
                nums = r.json().get("incoming_phone_numbers", [])
                if nums:
                    return str(nums[0].get("phone_number"))
        except Exception:
            pass

        try:
            r = await client.get(
                f"{TWILIO_API_BASE}/Accounts/{account_sid}/OutgoingCallerIds.json?PageSize=1",
                auth=(account_sid, auth_token),
                timeout=5.0,
            )
            if r.status_code == 200:
                ids = r.json().get("outgoing_caller_ids", [])
                if ids:
                    return str(ids[0].get("phone_number"))
        except Exception:
            pass

        try:
            r = await client.get(
                f"{TWILIO_API_BASE}/Accounts/{account_sid}/Calls.json?PageSize=10",
                auth=(account_sid, auth_token),
                timeout=5.0,
            )
            if r.status_code == 200:
                calls = r.json().get("calls", [])
                for c in calls:
                    from_num = str(c.get("from") or "")
                    if from_num.startswith("+"):
                        return from_num
        except Exception:
            pass

    return None


class LiveKitGateway(Protocol):
    """Abstraction over LiveKit SIP / Room / Egress RPCs for deterministic testing."""

    async def create_outbound_room_and_sip_participant(
        self,
        *,
        room_name: str,
        agent_name: str,
        dispatch_metadata: str,
        sip_trunk_id: str,
        sip_call_to: str,
        participant_identity: str,
        participant_name: str,
        caller_id: str,
    ) -> dict[str, Any]: ...

    async def sync_sip_trunk(
        self,
        *,
        trunk: TelephonyTrunk,
        auth_credentials: dict[str, Any],
        agent_name: str,
        inbound_agent_id: uuid.UUID | None,
    ) -> dict[str, str | None]: ...

    async def transfer_sip_participant(
        self,
        *,
        room_name: str,
        participant_identity: str,
        transfer_to: str,
        play_dialtone: bool,
    ) -> None: ...

    async def start_room_audio_egress(
        self,
        *,
        room_name: str,
        storage_bucket: str,
        storage_key: str,
    ) -> str | None: ...

    async def delete_room(self, room_name: str) -> None: ...


class LiveKitSDKGateway:
    """Real LiveKit API implementation for SIP trunking, Egress recording, and handoff."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def _require_livekit(self) -> None:
        if (
            not self._settings.livekit_url
            or not self._settings.livekit_api_key
            or not self._settings.livekit_api_secret
        ):
            raise ValidationDomainError(
                "LiveKit credentials (LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET) "
                "must be configured for SIP telephony operations"
            )

    def _client(self) -> api.LiveKitAPI:
        self._require_livekit()
        return api.LiveKitAPI(
            url=self._settings.livekit_internal_url or self._settings.livekit_url,
            api_key=self._settings.livekit_api_key,
            api_secret=self._settings.livekit_api_secret,
        )

    async def create_outbound_room_and_sip_participant(
        self,
        *,
        room_name: str,
        agent_name: str,
        dispatch_metadata: str,
        sip_trunk_id: str,
        sip_call_to: str,
        participant_identity: str,
        participant_name: str,
        caller_id: str,
    ) -> dict[str, Any]:
        lk = self._client()
        try:
            await lk.room.create_room(
                proto_room.CreateRoomRequest(
                    name=room_name,
                    metadata=dispatch_metadata,
                    agents=[
                        proto_ad.RoomAgentDispatch(
                            agent_name=agent_name,
                            metadata=dispatch_metadata,
                        )
                    ],
                )
            )
            sip_info = await lk.sip.create_sip_participant(
                proto_sip.CreateSIPParticipantRequest(
                    sip_trunk_id=sip_trunk_id,
                    sip_call_to=sip_call_to,
                    sip_number=caller_id,
                    room_name=room_name,
                    participant_identity=participant_identity,
                    participant_name=participant_name,
                    play_dialtone=True,
                )
            )
            return {
                "sip_call_id": getattr(sip_info, "sip_call_id", None) or None,
                "participant_identity": getattr(sip_info, "participant_identity", None)
                or participant_identity,
            }
        finally:
            await lk.aclose()

    async def sync_sip_trunk(
        self,
        *,
        trunk: TelephonyTrunk,
        auth_credentials: dict[str, Any],
        agent_name: str,
        inbound_agent_id: uuid.UUID | None,
    ) -> dict[str, str | None]:
        lk = self._client()
        try:
            sip_username = str(
                auth_credentials.get("sip_username") or auth_credentials.get("username") or ""
            )
            sip_password = str(
                auth_credentials.get("sip_password") or auth_credentials.get("password") or ""
            )

            outbound_id = trunk.livekit_trunk_id
            inbound_id = trunk.config_json.get("livekit_inbound_trunk_id")
            dispatch_rule_id = trunk.config_json.get("livekit_dispatch_rule_id")

            if trunk.direction in {"outbound", "both"} and not outbound_id:
                if not sip_username or not sip_password:
                    raise ValidationDomainError(
                        "SIP username and password are required to create an outbound "
                        "trunk; use an existing LiveKit trunk for IP authentication"
                    )
                out_info = await lk.sip.create_sip_outbound_trunk(
                    proto_sip.CreateSIPOutboundTrunkRequest(
                        trunk=proto_sip.SIPOutboundTrunkInfo(
                            name=f"{trunk.name} (Outbound)",
                            address=trunk.sip_domain,
                            numbers=[trunk.caller_id],
                            auth_username=sip_username,
                            auth_password=sip_password,
                        )
                    )
                )
                outbound_id = out_info.sip_trunk_id

            if trunk.direction in {"inbound", "both"}:
                if not inbound_id:
                    in_info = await lk.sip.create_sip_inbound_trunk(
                        proto_sip.CreateSIPInboundTrunkRequest(
                            trunk=proto_sip.SIPInboundTrunkInfo(
                                name=f"{trunk.name} (Inbound)",
                                numbers=[trunk.caller_id],
                                auth_username=sip_username,
                                auth_password=sip_password,
                            )
                        )
                    )
                    inbound_id = in_info.sip_trunk_id

                if inbound_id and not dispatch_rule_id:
                    dispatch_meta = json.dumps(
                        {
                            "organization_id": str(trunk.organization_id),
                            "telephony_trunk_id": str(trunk.id),
                            "agent_id": str(inbound_agent_id) if inbound_agent_id else None,
                            "direction": "inbound",
                        }
                    )
                    rule_info = await lk.sip.create_sip_dispatch_rule(
                        proto_sip.CreateSIPDispatchRuleRequest(
                            name=f"{trunk.name} Inbound Rule",
                            trunk_ids=[inbound_id],
                            rule=proto_sip.SIPDispatchRule(
                                dispatch_rule_individual=proto_sip.SIPDispatchRuleIndividual(
                                    room_prefix=f"sip-in-{trunk.organization_id.hex[:8]}-",
                                )
                            ),
                            room_config=proto_room.RoomConfiguration(
                                agents=[
                                    proto_ad.RoomAgentDispatch(
                                        agent_name=agent_name,
                                        metadata=dispatch_meta,
                                    )
                                ]
                            ),
                        )
                    )
                    dispatch_rule_id = rule_info.sip_dispatch_rule_id

            return {
                "livekit_outbound_trunk_id": outbound_id,
                "livekit_inbound_trunk_id": inbound_id,
                "livekit_dispatch_rule_id": dispatch_rule_id,
            }
        finally:
            await lk.aclose()

    async def transfer_sip_participant(
        self,
        *,
        room_name: str,
        participant_identity: str,
        transfer_to: str,
        play_dialtone: bool,
    ) -> None:
        lk = self._client()
        try:
            resolved_identity = participant_identity
            try:
                participants = await lk.room.list_participants(
                    proto_room.ListParticipantsRequest(room=room_name)
                )
                for p in getattr(participants, "participants", []):
                    if getattr(p, "kind", None) == proto_models.ParticipantInfo.Kind.SIP:
                        resolved_identity = p.identity
                        break
            except Exception:
                pass

            await lk.sip.transfer_sip_participant(
                proto_sip.TransferSIPParticipantRequest(
                    room_name=room_name,
                    participant_identity=resolved_identity,
                    transfer_to=transfer_to,
                    play_dialtone=play_dialtone,
                )
            )
        finally:
            await lk.aclose()

    async def start_room_audio_egress(
        self,
        *,
        room_name: str,
        storage_bucket: str,
        storage_key: str,
    ) -> str | None:
        if (
            not self._settings.livekit_url
            or not self._settings.s3_access_key
            or not self._settings.s3_secret_key
        ):
            raise ValidationDomainError("Configure LiveKit and recording storage credentials")
        lk = self._client()
        try:
            existing = await lk.egress.list_egress(
                proto_egress.ListEgressRequest(room_name=room_name)
            )
            for item in existing.items:
                if any(
                    output.filepath == storage_key for output in item.room_composite.file_outputs
                ):
                    return item.egress_id
            egress_info = await lk.egress.start_room_composite_egress(
                proto_egress.RoomCompositeEgressRequest(
                    room_name=room_name,
                    audio_only=True,
                    file_outputs=[
                        proto_egress.EncodedFileOutput(
                            file_type=proto_egress.EncodedFileType.OGG,
                            filepath=storage_key,
                            s3=proto_egress.S3Upload(
                                access_key=self._settings.s3_access_key,
                                secret=self._settings.s3_secret_key,
                                region=self._settings.s3_region,
                                bucket=storage_bucket,
                                endpoint=self._settings.s3_endpoint_url or "",
                                force_path_style=bool(self._settings.s3_endpoint_url),
                            ),
                        )
                    ],
                )
            )
            return getattr(egress_info, "egress_id", None) or None
        finally:
            await lk.aclose()

    async def delete_room(self, room_name: str) -> None:
        lk = self._client()
        try:
            await lk.room.delete_room(proto_room.DeleteRoomRequest(room=room_name))
        finally:
            await lk.aclose()


def verify_twilio_signature(
    *,
    request_url: str,
    form_params: dict[str, str],
    signature_header: str | None,
    auth_token: str,
) -> bool:
    """Validate X-Twilio-Signature HMAC-SHA1 according to Twilio webhook spec."""
    if not signature_header or not auth_token:
        return False
    payload = request_url + "".join(f"{k}{form_params[k]}" for k in sorted(form_params.keys()))
    digest = hmac.new(auth_token.encode("utf-8"), payload.encode("utf-8"), hashlib.sha1).digest()
    expected = base64.b64encode(digest).decode("ascii")
    return hmac.compare_digest(expected, signature_header.strip())


async def publish_live_call_event(
    redis_url: str, call_session_id: uuid.UUID, payload: dict[str, Any]
) -> None:
    """Best-effort publish to Redis channel consumed by WS Live Call monitor."""
    client: aioredis.Redis | None = None
    try:
        client = aioredis.from_url(redis_url, decode_responses=True, protocol=2)
        await client.publish(f"calls:{call_session_id}:events", json.dumps(payload))
    except Exception as exc:
        logger.debug("telephony.redis_publish_skipped", error=str(exc))
    finally:
        if client is not None:
            await client.aclose()


def normalize_sip_transfer_target(raw_target: str) -> str:
    """Normalize E.164 phone or SIP URI into LiveKit transfer_to target."""
    cleaned = raw_target.strip()
    if cleaned.lower().startswith(("sip:", "tel:")):
        return cleaned
    if cleaned.startswith("+") and cleaned[1:].isdigit():
        return f"tel:{cleaned}"
    raise ValidationDomainError(
        "Transfer target must be an E.164 phone number (+...) or a valid sip:/tel: URI"
    )


class TelephonyService:
    """Orchestrates compliant outbound dialing, SIP trunk sync, transfer, and call control."""

    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        *,
        gateway: LiveKitGateway | None = None,
    ) -> None:
        self._session = session
        self._settings = settings
        self._gateway: LiveKitGateway = gateway or LiveKitSDKGateway(settings)
        self._agent_repo = AgentRepository(session)
        self._provider_repo = ProviderRepository(session)
        self._call_repo = CallRepository(session)
        self._identity_repo = IdentityRepository(session)
        self._compliance = ComplianceService(session)
        self._cipher = SecretCipher(settings.encryption_key)

    async def resolve_inbound_session(
        self,
        *,
        room_name: str,
        sip_trunk_id: str | None = None,
        called_number: str | None = None,
        caller_phone: str | None = None,
        sip_call_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> CallSession | None:
        from sqlalchemy.dialects.postgresql import insert

        existing = await self._call_repo.get_call_by_room_for_webhook(room_name)
        if existing:
            return (
                existing
                if existing.termination_reason not in {"data_erased", "data_expired"}
                else None
            )
        meta = metadata or {}
        trunk = await self._provider_repo.find_trunk_for_inbound_webhook(
            livekit_trunk_id=sip_trunk_id,
            called_number=called_number,
            trunk_id=uuid.UUID(meta["telephony_trunk_id"])
            if meta.get("telephony_trunk_id")
            else None,
        )
        if not trunk or not trunk.config_json.get("inbound_agent_id"):
            return None
        agent = await self._agent_repo.get_agent(
            trunk.organization_id,
            uuid.UUID(trunk.config_json["inbound_agent_id"]),
            with_active_version=True,
        )
        if not agent or agent.status != "active" or not agent.active_version:
            return None
        from app.repositories.lead_repo import LeadRepository

        lead = (
            await LeadRepository(self._session).get_lead_by_phone(
                trunk.organization_id, caller_phone
            )
            if caller_phone
            else None
        )
        await self._session.execute(
            insert(CallSession)
            .values(
                id=uuid.uuid4(),
                organization_id=trunk.organization_id,
                agent_id=agent.id,
                agent_version_id=agent.active_version.id,
                lead_id=lead.id if lead else None,
                telephony_trunk_id=trunk.id,
                direction="inbound",
                livekit_room_name=room_name,
                sip_call_id=sip_call_id,
                from_number=caller_phone,
                to_number=called_number or trunk.caller_id,
                status="ringing",
                language_detected=meta.get("language_override")
                or (lead.preferred_language if lead else None),
                current_stage="INTRODUCTION",
            )
            .on_conflict_do_nothing(index_elements=[CallSession.livekit_room_name])
        )
        await self._session.commit()
        return await self._call_repo.get_call_by_room_for_webhook(room_name)

    async def _enforce_trunk_cps(self, trunk: TelephonyTrunk) -> None:
        """Enforce calls-per-second rate limit per trunk using Redis fixed 1s window."""
        client: aioredis.Redis | None = None
        try:
            client = aioredis.from_url(self._settings.redis_url, decode_responses=True, protocol=2)
            sec_bucket = int(datetime.now(UTC).timestamp())
            key = f"trunk:cps:{trunk.id}:{sec_bucket}"
            count, _ = await client.pipeline(transaction=True).incr(key).expire(key, 3).execute()
            if count > trunk.cps_limit:
                raise ValidationDomainError(
                    f"Trunk CPS limit exceeded ({trunk.cps_limit} calls/sec)",
                    details={"trunk_id": str(trunk.id), "cps_limit": trunk.cps_limit},
                )
        except ValidationDomainError:
            raise
        except Exception as exc:
            raise ValidationDomainError(
                "CPS rate limit enforcement is unavailable; dialing deferred"
            ) from exc
        finally:
            if client is not None:
                await client.aclose()

    async def sync_trunk_to_livekit(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        trunk_id: uuid.UUID,
    ) -> TrunkSyncOut:
        trunk = await self._provider_repo.get_trunk(organization_id, trunk_id)
        if not trunk:
            raise NotFoundError("Telephony trunk not found")

        creds = self._cipher.decrypt_dict(trunk.encrypted_auth_json)
        raw_agent_id = trunk.config_json.get("inbound_agent_id")
        inbound_agent_id = uuid.UUID(str(raw_agent_id)) if raw_agent_id else None
        if trunk.direction in {"inbound", "both"}:
            if inbound_agent_id is None:
                raise ValidationDomainError("Select inbound_agent_id in this trunk's configuration")
            inbound_agent = await self._agent_repo.get_agent(
                organization_id, inbound_agent_id, with_active_version=True
            )
            if not inbound_agent or not inbound_agent.active_version:
                raise ValidationDomainError("The configured inbound agent is unavailable")

        synced_ids = await self._gateway.sync_sip_trunk(
            trunk=trunk,
            auth_credentials=creds,
            agent_name=self._settings.livekit_agent_name,
            inbound_agent_id=inbound_agent_id,
        )

        updated_cfg = dict(trunk.config_json or {})
        if synced_ids.get("livekit_inbound_trunk_id"):
            updated_cfg["livekit_inbound_trunk_id"] = synced_ids["livekit_inbound_trunk_id"]
        if synced_ids.get("livekit_dispatch_rule_id"):
            updated_cfg["livekit_dispatch_rule_id"] = synced_ids["livekit_dispatch_rule_id"]
        trunk.config_json = updated_cfg
        if synced_ids.get("livekit_outbound_trunk_id"):
            trunk.livekit_trunk_id = synced_ids["livekit_outbound_trunk_id"]

        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="telephony_trunk.sync_livekit",
            resource_type="telephony_trunk",
            resource_id=str(trunk.id),
            metadata=synced_ids,
        )
        await self._session.commit()

        return TrunkSyncOut(
            telephony_trunk_id=trunk.id,
            livekit_outbound_trunk_id=trunk.livekit_trunk_id,
            livekit_inbound_trunk_id=updated_cfg.get("livekit_inbound_trunk_id"),
            livekit_dispatch_rule_id=updated_cfg.get("livekit_dispatch_rule_id"),
            inbound_agent_id=inbound_agent_id,
            synced=True,
            message="Telephony trunk synchronized with LiveKit SIP",
        )

    async def initiate_outbound_call(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID | None,
        payload: OutboundCallRequest,
        campaign_id: uuid.UUID | None = None,
        call_job_id: uuid.UUID | None = None,
        campaign_instructions: str | None = None,
    ) -> OutboundCallOut:
        if payload.telephony_trunk_id is None:
            raise ValidationDomainError("Select an explicit outbound SIP trunk")
        from sqlalchemy import select

        from app.db.models.call import CallJob
        from app.db.models.crm import Campaign, CampaignLead

        await self._session.execute(
            select(TelephonyTrunk.id)
            .where(
                TelephonyTrunk.id == payload.telephony_trunk_id,
                TelephonyTrunk.organization_id == organization_id,
            )
            .with_for_update()
        )
        if campaign_id:
            campaign = await self._session.scalar(
                select(Campaign)
                .where(
                    Campaign.id == campaign_id,
                    Campaign.organization_id == organization_id,
                )
                .with_for_update()
            )
            from app.repositories.campaign_repo import CampaignRepository

            active = await CampaignRepository(self._session).count_active_calls_for_campaign(
                organization_id, campaign_id
            )
            if (
                not campaign
                or campaign.status != "running"
                or active >= campaign.concurrent_call_limit
            ):
                raise ValidationDomainError(
                    "Campaign concurrency limit reached or campaign stopped"
                )
        agent = await self._agent_repo.get_agent(
            organization_id, payload.agent_id, with_active_version=True
        )
        if not agent or not agent.active_version:
            raise NotFoundError("Voice agent or published active version not found")

        compliance: ComplianceCheckOut
        compliance, lead, trunk = await self._compliance.evaluate_outbound_call(
            organization_id=organization_id,
            phone_e164=payload.to_number,
            lead_id=payload.lead_id,
            telephony_trunk_id=payload.telephony_trunk_id,
            call_type=payload.call_type,
            calling_hours_json=payload.calling_hours_json,
            bypass_calling_hours=payload.bypass_calling_hours,
        )
        if not compliance.allowed or trunk is None:
            self._identity_repo.add_audit_event(
                organization_id=organization_id,
                actor_user_id=actor_user_id,
                action="call.outbound_blocked",
                resource_type="lead" if lead else "phone",
                resource_id=str(lead.id) if lead else compliance.phone_e164,
                metadata={"reasons": compliance.reasons, "call_type": payload.call_type},
            )
            await self._session.commit()
            raise ValidationDomainError(
                "Outbound call blocked by compliance & capacity gate: "
                + "; ".join(compliance.reasons),
                details=compliance.model_dump(mode="json"),
            )

        if not trunk.livekit_trunk_id:
            raise ValidationDomainError(
                f"SIP trunk '{trunk.name}' does not have a LiveKit trunk ID configured. "
                "Set livekit_trunk_id or run Sync to LiveKit SIP first."
            )

        await self._enforce_trunk_cps(trunk)

        call_id = uuid.uuid4()
        room_name = f"sip-out-{organization_id.hex[:8]}-{call_id.hex[:12]}"
        sip_identity = f"pstn-{call_id.hex[:12]}"
        dispatch_metadata = json.dumps(
            {
                "call_session_id": str(call_id),
                "organization_id": str(organization_id),
                "agent_id": str(agent.id),
                "agent_version_id": str(agent.active_version.id),
                "telephony_trunk_id": str(trunk.id),
                "lead_id": str(lead.id) if lead else None,
                "to_number": compliance.phone_e164,
                "from_number": trunk.caller_id,
                "sip_participant_identity": sip_identity,
                "language_override": payload.language_override
                or (lead.preferred_language if lead else None),
                "direction": "outbound",
                "campaign_id": str(campaign_id) if campaign_id else None,
                "campaign_instructions": campaign_instructions,
            }
        )

        call_session = CallSession(
            id=call_id,
            organization_id=organization_id,
            call_job_id=call_job_id,
            campaign_id=campaign_id,
            agent_id=agent.id,
            agent_version_id=agent.active_version.id,
            lead_id=lead.id if lead else None,
            telephony_trunk_id=trunk.id,
            direction="outbound",
            livekit_room_name=room_name,
            from_number=trunk.caller_id,
            to_number=compliance.phone_e164,
            language_detected=payload.language_override,
            current_stage="INTRODUCTION",
            status="initiated",
        )
        self._call_repo.add_call_session(call_session)
        await self._session.flush()
        if call_job_id:
            job = await self._session.get(CallJob, call_job_id)
            claimed_lead = await self._session.get(CampaignLead, job.campaign_lead_id)
            claimed_lead.last_call_id = call_id
        recording = None
        if payload.record_call and self._settings.sip_recording_enabled:
            org = await self._identity_repo.get_organization_by_id(organization_id)
            recording = CallRecording(
                call_session_id=call_id,
                organization_id=organization_id,
                storage_bucket=self._settings.s3_bucket_recordings,
                storage_key=f"recordings/{organization_id}/{call_id}.ogg",
                format="ogg",
                retention_until=datetime.now(UTC) + timedelta(days=org.data_retention_days),
            )
            self._call_repo.add_recording(recording)
        await self._session.commit()

        try:
            sip_res = await self._gateway.create_outbound_room_and_sip_participant(
                room_name=room_name,
                agent_name=self._settings.livekit_agent_name,
                dispatch_metadata=dispatch_metadata,
                sip_trunk_id=trunk.livekit_trunk_id,
                sip_call_to=compliance.phone_e164,
                participant_identity=sip_identity,
                participant_name=lead.full_name if lead else compliance.phone_e164,
                caller_id=trunk.caller_id,
            )
            await self._session.execute(
                update(CallSession)
                .where(
                    CallSession.id == call_id,
                    CallSession.organization_id == organization_id,
                )
                .values(
                    sip_call_id=sip_res.get("sip_call_id"),
                    status=case(
                        (CallSession.status == "initiated", "ringing"),
                        else_=CallSession.status,
                    ),
                )
            )
            await self._session.refresh(call_session)
        except Exception as exc:
            call_session.termination_reason = "dispatch_outcome_unknown"
            await self._session.commit()
            raise ValidationDomainError(
                "The carrier outcome is unknown. Check this call before retrying.",
                error_code="dispatch_outcome_unknown",
                details={"call_session_id": str(call_id)},
            ) from exc

        recording_egress_id: str | None = None
        if recording is not None:
            try:
                recording.egress_id = await self._gateway.start_room_audio_egress(
                    room_name=room_name,
                    storage_bucket=recording.storage_bucket,
                    storage_key=recording.storage_key,
                )
                recording_egress_id = recording.egress_id
            except Exception as exc:
                logger.warning(
                    "telephony.egress_start_pending",
                    error_type=type(exc).__name__,
                    call_id=str(call_id),
                )

        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="call.outbound_initiated",
            resource_type="call_session",
            resource_id=str(call_id),
            metadata={
                "to_number": compliance.phone_e164,
                "trunk_id": str(trunk.id),
                "recording_egress_id": recording_egress_id,
            },
        )
        await self._session.commit()

        await publish_live_call_event(
            self._settings.redis_url,
            call_id,
            {
                "type": "call_state",
                "call_session_id": str(call_id),
                "status": call_session.status,
                "current_stage": call_session.current_stage,
            },
        )

        return OutboundCallOut(
            call_session_id=call_id,
            room_name=room_name,
            sip_call_id=call_session.sip_call_id,
            from_number=trunk.caller_id,
            to_number=compliance.phone_e164,
            telephony_trunk_id=trunk.id,
            agent_id=agent.id,
            agent_version_id=agent.active_version.id,
            status=call_session.status,
            recording_egress_id=recording_egress_id,
        )

    async def transfer_call(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        call_id: uuid.UUID,
        payload: CallTransferRequest,
    ) -> CallTransferOut:
        call = await self._call_repo.get_call(organization_id, call_id)
        if not call:
            raise NotFoundError("Call session not found")
        if call.status in {"completed", "failed", "no_answer", "busy"}:
            raise ValidationDomainError(f"Cannot transfer a call in '{call.status}' state")

        next_seq = await self._call_repo.next_transcript_sequence(organization_id, call_id)

        if payload.mode == "warm_operator":
            if (
                not self._settings.livekit_url
                or not self._settings.livekit_api_key
                or not self._settings.livekit_api_secret
            ):
                raise ValidationDomainError(
                    "LiveKit credentials are required for warm operator WebRTC takeover"
                )
            token = (
                api.AccessToken(
                    api_key=self._settings.livekit_api_key,
                    api_secret=self._settings.livekit_api_secret,
                )
                .with_identity(f"operator-{actor_user_id.hex[:8]}")
                .with_name("Human Supervisor")
                .with_grants(
                    api.VideoGrants(
                        room_join=True,
                        room=call.livekit_room_name,
                        can_publish=True,
                        can_subscribe=True,
                    )
                )
                .to_jwt()
            )
            call.current_stage = "HUMAN_HANDOFF"
            call.status = "transferred"
            self._call_repo.add_transcript_segment(
                TranscriptSegment(
                    call_session_id=call.id,
                    organization_id=organization_id,
                    sequence_num=next_seq,
                    speaker="system",
                    text=f"Supervisor joined room for warm handoff ({payload.reason}).",
                )
            )
            self._identity_repo.add_audit_event(
                organization_id=organization_id,
                actor_user_id=actor_user_id,
                action="call.warm_handoff",
                resource_type="call_session",
                resource_id=str(call.id),
                metadata={"reason": payload.reason},
            )
            await self._session.commit()
            await publish_live_call_event(
                self._settings.redis_url,
                call.id,
                {
                    "type": "call_state",
                    "call_session_id": str(call.id),
                    "status": call.status,
                    "current_stage": call.current_stage,
                },
            )
            return CallTransferOut(
                call_session_id=call.id,
                mode="warm_operator",
                status=call.status,
                current_stage=call.current_stage,
                room_name=call.livekit_room_name,
                operator_token=token,
                livekit_url=self._settings.livekit_url,
            )

        if not payload.target_phone_or_sip_uri:
            raise ValidationDomainError(
                "target_phone_or_sip_uri is required when mode is 'cold_sip'"
            )
        target = normalize_sip_transfer_target(payload.target_phone_or_sip_uri)
        participant_identity = f"pstn-{call.id.hex[:12]}"
        await self._gateway.transfer_sip_participant(
            room_name=call.livekit_room_name,
            participant_identity=participant_identity,
            transfer_to=target,
            play_dialtone=payload.play_dialtone,
        )

        call.status = "transferred"
        call.current_stage = "HUMAN_HANDOFF"
        call.termination_reason = f"cold_sip_transfer:{target}"
        call.ended_at = datetime.now(UTC)
        if call.answered_at:
            ans = (
                call.answered_at.replace(tzinfo=UTC)
                if call.answered_at.tzinfo is None
                else call.answered_at
            )
            call.duration_seconds = max(int((call.ended_at - ans).total_seconds()), 0)

        self._call_repo.add_transcript_segment(
            TranscriptSegment(
                call_session_id=call.id,
                organization_id=organization_id,
                sequence_num=next_seq,
                speaker="system",
                text=f"Cold SIP transfer executed to {target} ({payload.reason}).",
            )
        )
        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="call.cold_sip_transfer",
            resource_type="call_session",
            resource_id=str(call.id),
            metadata={"target": target, "reason": payload.reason},
        )
        if call.campaign_id:
            from app.services.campaign_service import CampaignService

            await CampaignService.reconcile_call_to_campaign(self._session, call)
        await self._session.commit()
        await publish_live_call_event(
            self._settings.redis_url,
            call.id,
            {
                "type": "call_state",
                "call_session_id": str(call.id),
                "status": call.status,
                "current_stage": call.current_stage,
            },
        )
        return CallTransferOut(
            call_session_id=call.id,
            mode="cold_sip",
            status=call.status,
            current_stage=call.current_stage,
            room_name=call.livekit_room_name,
            transfer_target=target,
        )

    async def terminate_call(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        call_id: uuid.UUID,
        reason: str = "operator_terminated",
    ) -> CallSession:
        call = await self._call_repo.get_call(organization_id, call_id)
        if not call:
            raise NotFoundError("Call session not found")

        if self._settings.livekit_url and self._settings.livekit_api_key:
            try:
                await self._gateway.delete_room(call.livekit_room_name)
            except Exception as exc:
                logger.warning(
                    "telephony.delete_room_skipped",
                    room_name=call.livekit_room_name,
                    error=str(exc),
                )

        now = datetime.now(UTC)
        call.status = "completed"
        call.termination_reason = reason
        call.ended_at = now
        if call.answered_at:
            ans = (
                call.answered_at.replace(tzinfo=UTC)
                if call.answered_at.tzinfo is None
                else call.answered_at
            )
            call.duration_seconds = max(int((now - ans).total_seconds()), 0)

        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="call.terminate",
            resource_type="call_session",
            resource_id=str(call.id),
            metadata={"reason": reason},
        )
        if call.campaign_id:
            from app.services.campaign_service import CampaignService

            await CampaignService.reconcile_call_to_campaign(self._session, call, now_utc=now)
        await self._session.commit()
        await self._session.refresh(call)

        await publish_live_call_event(
            self._settings.redis_url,
            call.id,
            {
                "type": "call_state",
                "call_session_id": str(call.id),
                "status": call.status,
                "current_stage": call.current_stage,
            },
        )
        return call

    async def delete_call_session(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        call_id: uuid.UUID,
    ) -> None:
        """Delete a call session record after best-effort LiveKit room cleanup."""
        call = await self._call_repo.get_call(organization_id, call_id)
        if not call:
            raise NotFoundError("Call session not found")

        if self._settings.livekit_url and self._settings.livekit_api_key:
            try:
                await self._gateway.delete_room(call.livekit_room_name)
            except Exception as exc:
                logger.warning(
                    "telephony.delete_room_skipped",
                    room_name=call.livekit_room_name,
                    error=str(exc),
                )

        await self._call_repo.delete_call_session(organization_id, call_id)
        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="call.delete",
            resource_type="call_session",
            resource_id=str(call_id),
            metadata={"room_name": call.livekit_room_name},
        )
        await self._session.commit()
