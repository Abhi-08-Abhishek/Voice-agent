from __future__ import annotations

import time
import uuid

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from agent_core.mcp_helpers import validate_composio_api_key
from app.core.config import Settings
from app.core.exceptions import NotFoundError, ValidationDomainError
from app.core.security import SecretCipher, mask_credentials_dict
from app.db.models.provider import ProviderConfiguration, TelephonyTrunk
from app.repositories.identity_repo import IdentityRepository
from app.repositories.provider_repo import ProviderRepository
from app.schemas.provider import (
    ProviderCreate,
    ProviderTestOut,
    ProviderUpdate,
    TelephonyTrunkCreate,
    TelephonyTrunkUpdate,
)
from app.services.neo4j_service import validate_neo4j_credentials, verify_neo4j_connection


class ProviderService:
    """Manages encrypted AI/MCP provider configs and Twilio/SIP telephony trunks."""

    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self._settings = settings
        self._session = session
        self._repo = ProviderRepository(session)
        self._identity_repo = IdentityRepository(session)
        self._cipher = SecretCipher(settings.encryption_key)

    async def list_providers(
        self,
        organization_id: uuid.UUID,
        *,
        category: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[ProviderConfiguration], int, int]:
        return await self._repo.list_providers(
            organization_id, category=category, page=page, page_size=page_size
        )

    async def create_provider(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        payload: ProviderCreate,
    ) -> ProviderConfiguration:
        if payload.category in {"stt", "tts", "llm", "realtime"}:
            from voice_worker.providers.registry import validate_provider_options

            try:
                validate_provider_options(
                    payload.provider_key, payload.category, payload.config_json
                )
            except ValueError as exc:
                raise ValidationDomainError(str(exc)) from exc
        if payload.is_default:
            await self._repo.clear_default_for_category(organization_id, payload.category)

        if payload.category == "graph":
            if payload.provider_key.strip().lower() != "neo4j":
                raise ValidationDomainError(
                    "Only 'neo4j' is currently supported for graph providers"
                )
            creds = validate_neo4j_credentials(payload.credentials, payload.config_json)
            await verify_neo4j_connection(creds)

        if payload.category == "composio":
            composio_key = str(payload.credentials.get("api_key") or "").strip()
            err_msg = await validate_composio_api_key(
                composio_key, timeout_sec=10.0, raise_on_network_error=False
            )
            if err_msg:
                raise ValidationDomainError(err_msg)

        provider = ProviderConfiguration(
            organization_id=organization_id,
            name=payload.name.strip(),
            category=payload.category,
            provider_key=payload.provider_key.strip().lower(),
            encrypted_credentials=self._cipher.encrypt_dict(payload.credentials),
            credentials_hint_json=mask_credentials_dict(payload.credentials),
            config_json=payload.config_json,
            is_default=payload.is_default,
        )
        self._repo.add_provider(provider)
        await self._session.flush()

        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="provider.create",
            resource_type="provider_configuration",
            resource_id=str(provider.id),
            metadata={"category": provider.category, "provider_key": provider.provider_key},
        )
        await self._session.commit()
        await self._session.refresh(provider)
        return provider

    async def update_provider(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        provider_id: uuid.UUID,
        payload: ProviderUpdate,
    ) -> ProviderConfiguration:
        provider = await self._repo.get_provider(organization_id, provider_id)
        if not provider:
            raise NotFoundError("Provider configuration not found")

        if payload.is_default is True:
            await self._repo.clear_default_for_category(organization_id, provider.category)

        if provider.category == "graph" and (
            payload.credentials is not None or payload.config_json is not None
        ):
            effective_creds = (
                payload.credentials
                if payload.credentials is not None
                else self._cipher.decrypt_dict(provider.encrypted_credentials)
            )
            effective_cfg = (
                payload.config_json if payload.config_json is not None else provider.config_json
            )
            validated = validate_neo4j_credentials(effective_creds, effective_cfg)
            await verify_neo4j_connection(validated)

        if payload.name is not None:
            provider.name = payload.name.strip()
        if payload.credentials is not None:
            provider.encrypted_credentials = self._cipher.encrypt_dict(payload.credentials)
            provider.credentials_hint_json = mask_credentials_dict(payload.credentials)
        if payload.config_json is not None:
            if provider.category in {"stt", "tts", "llm", "realtime"}:
                from voice_worker.providers.registry import validate_provider_options

                try:
                    validate_provider_options(
                        provider.provider_key, provider.category, payload.config_json
                    )
                except ValueError as exc:
                    raise ValidationDomainError(str(exc)) from exc
            provider.config_json = payload.config_json
        if payload.is_default is not None:
            provider.is_default = payload.is_default
        if payload.is_active is not None:
            provider.is_active = payload.is_active

        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="provider.update",
            resource_type="provider_configuration",
            resource_id=str(provider.id),
            metadata={"credentials_rotated": payload.credentials is not None},
        )
        await self._session.commit()
        await self._session.refresh(provider)
        return provider

    async def test_provider(
        self,
        *,
        organization_id: uuid.UUID,
        provider_id: uuid.UUID,
    ) -> ProviderTestOut:
        """Execute a live connectivity/auth test for a saved provider credential."""
        provider = await self._repo.get_provider(organization_id, provider_id)
        if not provider:
            raise NotFoundError("Provider configuration not found")

        if not provider.is_active:
            raise ValidationDomainError("Activate this provider before testing it")
        creds = self._cipher.decrypt_dict(provider.encrypted_credentials)
        started = time.perf_counter()
        try:
            if provider.category == "graph" and provider.provider_key == "neo4j":
                validated = validate_neo4j_credentials(creds, provider.config_json)
                await verify_neo4j_connection(validated)
            elif provider.category == "composio":
                error = await validate_composio_api_key(str(creds.get("api_key") or ""))
                if error:
                    raise ValueError(error)
            elif provider.category in {"mcp", "crm"}:
                from app.services.mcp_service import McpIntegrationService

                await McpIntegrationService(self._session, self._settings).discover_tools(
                    organization_id, provider_id
                )
            elif provider.provider_key in {"google", "gemini"} and provider.category == "tts":
                from google.cloud.texttospeech_v1 import TextToSpeechAsyncClient
                from google.oauth2.service_account import Credentials

                if not creds.get("service_account"):
                    raise ValueError("Google Cloud TTS requires service_account credentials")
                client = TextToSpeechAsyncClient(
                    credentials=Credentials.from_service_account_info(creds["service_account"])
                )
                try:
                    await client.list_voices(timeout=10)
                finally:
                    await client.transport.close()
            else:
                api_key = str(creds.get("api_key") or "").strip()
                if not api_key:
                    raise ValueError("An API key is required")
                probes = {
                    "openai": (
                        "https://api.openai.com/v1/models",
                        {"Authorization": f"Bearer {api_key}"},
                    ),
                    "groq": (
                        "https://api.groq.com/openai/v1/models",
                        {"Authorization": f"Bearer {api_key}"},
                    ),
                    "google": (
                        "https://generativelanguage.googleapis.com/v1beta/models",
                        {"x-goog-api-key": api_key},
                    ),
                    "gemini": (
                        "https://generativelanguage.googleapis.com/v1beta/models",
                        {"x-goog-api-key": api_key},
                    ),
                    "deepgram": (
                        "https://api.deepgram.com/v1/auth/token",
                        {"Authorization": f"Token {api_key}"},
                    ),
                    "sarvam": (
                        "https://api.sarvam.ai/v2/models",
                        {"api-subscription-key": api_key},
                    ),
                    "elevenlabs": ("https://api.elevenlabs.io/v1/user", {"xi-api-key": api_key}),
                    "cartesia": (
                        "https://api.cartesia.ai/voices",
                        {"Authorization": f"Bearer {api_key}", "Cartesia-Version": "2026-08-14"},
                    ),
                }
                probe = probes.get(provider.provider_key)
                if not probe:
                    return ProviderTestOut(
                        provider_id=provider.id,
                        ok=False,
                        verification="unverified",
                        latency_ms=None,
                        message="No authentication probe is implemented for this provider.",
                    )
                async with httpx.AsyncClient(timeout=10) as client:
                    response = await client.get(probe[0], headers=probe[1])
                if not response.is_success:
                    raise ValueError(f"Authentication probe returned HTTP {response.status_code}")
            return ProviderTestOut(
                provider_id=provider.id,
                ok=True,
                verification="verified",
                latency_ms=int((time.perf_counter() - started) * 1000),
                message="Provider authentication and connectivity verified.",
            )
        except Exception as exc:
            return ProviderTestOut(
                provider_id=provider.id,
                ok=False,
                verification="failed",
                latency_ms=int((time.perf_counter() - started) * 1000),
                message=str(exc),
            )

    async def delete_provider(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        provider_id: uuid.UUID,
    ) -> None:
        provider = await self._repo.get_provider(organization_id, provider_id)
        if not provider:
            raise NotFoundError("Provider configuration not found")

        await self._repo.delete_provider(provider)
        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="provider.delete",
            resource_type="provider_configuration",
            resource_id=str(provider_id),
        )
        await self._session.commit()

    async def list_trunks(
        self,
        organization_id: uuid.UUID,
        *,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[TelephonyTrunk], int, int]:
        return await self._repo.list_trunks(organization_id, page=page, page_size=page_size)

    async def create_trunk(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        payload: TelephonyTrunkCreate,
    ) -> TelephonyTrunk:
        caller_id = payload.caller_id.strip()
        if payload.direction in {"inbound", "both"}:
            from app.repositories.agent_repo import AgentRepository

            raw_agent = payload.config_json.get("inbound_agent_id")
            if not raw_agent:
                raise ValidationDomainError("Select an inbound agent for this trunk")
            try:
                inbound_id = uuid.UUID(str(raw_agent))
            except ValueError as exc:
                raise ValidationDomainError("Invalid inbound agent ID") from exc
            agent = await AgentRepository(self._session).get_agent(
                organization_id, inbound_id, with_active_version=True
            )
            if not agent or not agent.active_version:
                raise ValidationDomainError("The selected inbound agent is unavailable")
        trunk = TelephonyTrunk(
            organization_id=organization_id,
            name=payload.name.strip(),
            carrier=payload.carrier,
            direction=payload.direction,
            sip_domain=payload.sip_domain.strip(),
            livekit_trunk_id=payload.livekit_trunk_id,
            caller_id=caller_id,
            caller_id_series=payload.caller_id_series,
            cps_limit=payload.cps_limit,
            max_concurrent_calls=payload.max_concurrent_calls,
            encrypted_auth_json=self._cipher.encrypt_dict(payload.auth_credentials),
            auth_hint_json=mask_credentials_dict(payload.auth_credentials),
            config_json=payload.config_json,
        )
        self._repo.add_trunk(trunk)
        await self._session.flush()

        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="telephony_trunk.create",
            resource_type="telephony_trunk",
            resource_id=str(trunk.id),
            metadata={"carrier": trunk.carrier, "direction": trunk.direction},
        )
        await self._session.commit()
        await self._session.refresh(trunk)
        return trunk

    async def update_trunk(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        trunk_id: uuid.UUID,
        payload: TelephonyTrunkUpdate,
    ) -> TelephonyTrunk:
        trunk = await self._repo.get_trunk(organization_id, trunk_id)
        if not trunk:
            raise NotFoundError("Telephony trunk not found")

        update_data = payload.model_dump(exclude_unset=True)
        auth_credentials = update_data.pop("auth_credentials", None)
        for field, value in update_data.items():
            setattr(trunk, field, value)

        if auth_credentials is not None:
            trunk.encrypted_auth_json = self._cipher.encrypt_dict(auth_credentials)
            trunk.auth_hint_json = mask_credentials_dict(auth_credentials)

        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="telephony_trunk.update",
            resource_type="telephony_trunk",
            resource_id=str(trunk.id),
            metadata={"auth_rotated": auth_credentials is not None},
        )
        await self._session.commit()
        await self._session.refresh(trunk)
        return trunk

    async def delete_trunk(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        trunk_id: uuid.UUID,
    ) -> None:
        trunk = await self._repo.get_trunk(organization_id, trunk_id)
        if not trunk:
            raise NotFoundError("Telephony trunk not found")

        await self._repo.delete_trunk(trunk)
        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="telephony_trunk.delete",
            resource_type="telephony_trunk",
            resource_id=str(trunk_id),
        )
        await self._session.commit()
