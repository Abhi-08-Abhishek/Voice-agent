from __future__ import annotations

import json
import uuid

from livekit import api
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import NotFoundError, ValidationDomainError
from app.db.models.call import CallSession
from app.repositories.agent_repo import AgentRepository
from app.repositories.call_repo import CallRepository
from app.repositories.identity_repo import IdentityRepository
from app.schemas.call import SandboxSessionOut, SandboxSessionRequest


class SandboxService:
    """Issues LiveKit WebRTC test tokens and persists sandbox CallSession records."""

    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self._session = session
        self._settings = settings
        self._agent_repo = AgentRepository(session)
        self._call_repo = CallRepository(session)
        self._identity_repo = IdentityRepository(session)

    async def create_session(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        payload: SandboxSessionRequest,
    ) -> SandboxSessionOut:
        if (
            not self._settings.livekit_url
            or not self._settings.livekit_api_key
            or not self._settings.livekit_api_secret
        ):
            raise ValidationDomainError(
                "LiveKit credentials (LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET) "
                "must be configured before starting a WebRTC test call"
            )

        agent = await self._agent_repo.get_agent(
            organization_id, payload.agent_id, with_active_version=True
        )
        if not agent or not agent.active_version:
            raise NotFoundError("Voice agent or active version not found")

        call_id = uuid.uuid4()
        room_name = f"sandbox-{organization_id.hex[:8]}-{call_id.hex[:12]}"

        call_session = CallSession(
            id=call_id,
            organization_id=organization_id,
            agent_id=agent.id,
            agent_version_id=agent.active_version.id,
            lead_id=payload.lead_id,
            direction="webrtc_sandbox",
            livekit_room_name=room_name,
            language_detected=payload.language_override,
            current_stage="INTRODUCTION",
            status="initiated",
        )
        self._call_repo.add_call_session(call_session)

        dispatch_metadata = json.dumps(
            {
                "call_session_id": str(call_id),
                "organization_id": str(organization_id),
                "agent_id": str(agent.id),
                "agent_version_id": str(agent.active_version.id),
                "language_override": payload.language_override,
                "initial_message": payload.initial_message.strip()
                if payload.initial_message
                else None,
                "direction": "webrtc_sandbox",
            }
        )

        token = (
            api.AccessToken(
                api_key=self._settings.livekit_api_key,
                api_secret=self._settings.livekit_api_secret,
            )
            .with_identity(f"tester-{actor_user_id.hex[:8]}")
            .with_name(payload.participant_name.strip())
            .with_grants(
                api.VideoGrants(
                    room_join=True,
                    room=room_name,
                    can_publish=True,
                    can_subscribe=True,
                )
            )
            .with_room_config(
                api.RoomConfiguration(
                    agents=[
                        api.RoomAgentDispatch(
                            agent_name=self._settings.livekit_agent_name,
                            metadata=dispatch_metadata,
                        )
                    ]
                )
            )
            .to_jwt()
        )

        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="sandbox.session_create",
            resource_type="call_session",
            resource_id=str(call_id),
            metadata={"agent_id": str(agent.id), "room_name": room_name},
        )
        await self._session.commit()

        return SandboxSessionOut(
            call_session_id=call_id,
            room_name=room_name,
            livekit_url=self._settings.livekit_url,
            participant_token=token,
            agent_id=agent.id,
            agent_version_id=agent.active_version.id,
            agent_name=agent.name,
            version_number=agent.active_version.version_number,
        )
