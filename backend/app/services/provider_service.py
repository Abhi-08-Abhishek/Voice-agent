from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import NotFoundError, ValidationDomainError
from app.core.security import SecretCipher, mask_credentials_dict
from app.db.models.provider import ProviderConfiguration, TelephonyTrunk
from app.repositories.identity_repo import IdentityRepository
from app.repositories.provider_repo import ProviderRepository
from app.schemas.provider import (
    ProviderCreate,
    ProviderUpdate,
    TelephonyTrunkCreate,
    TelephonyTrunkUpdate,
)


class ProviderService:
    """Manages encrypted AI/MCP provider configs and Twilio/SIP telephony trunks."""

    def __init__(self, session: AsyncSession, settings: Settings) -> None:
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
        if payload.is_default:
            await self._repo.clear_default_for_category(organization_id, payload.category)

        if payload.category == "composio":
            composio_key = str(payload.credentials.get("api_key") or "").strip()
            if not composio_key:
                raise ValidationDomainError("Composio API key cannot be empty")
            import httpx
            async with httpx.AsyncClient(timeout=10.0) as client:
                if composio_key.startswith("ck_"):
                    # Composio Connect / MCP Consumer Key validation
                    try:
                        resp = await client.post(
                            "https://connect.composio.dev/mcp",
                            headers={"x-consumer-api-key": composio_key, "Content-Type": "application/json"},
                            json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "voice-agent", "version": "1.0"}}},
                        )
                        if resp.status_code == 401:
                            err_txt = resp.text
                            if "no matching Composio account" in err_txt or "rejected" in err_txt:
                                raise ValidationDomainError(
                                    f"Composio Connect MCP rejected this Consumer key ({composio_key[:5]}...{composio_key[-4:]}). "
                                    "Please check your key at https://dashboard.composio.dev/~/connect/settings/sessions"
                                )
                    except httpx.RequestError:
                        pass
                else:
                    # Composio Developer Project Key (ak_ or oak_) validation
                    try:
                        resp = await client.get(
                            "https://backend.composio.dev/api/v3/auth_configs",
                            headers={"x-api-key": composio_key},
                            params={"limit": 1},
                        )
                        if resp.status_code == 401:
                            err = resp.json().get("error", {})
                            msg = err.get("message") or "Invalid API key"
                            fix = err.get("suggested_fix") or "Please check your project API key at https://app.composio.dev/settings"
                            raise ValidationDomainError(f"Composio rejected this key: {msg}. {fix}")
                    except httpx.RequestError:
                        pass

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

        if payload.name is not None:
            provider.name = payload.name.strip()
        if payload.credentials is not None:
            provider.encrypted_credentials = self._cipher.encrypt_dict(payload.credentials)
            provider.credentials_hint_json = mask_credentials_dict(payload.credentials)
        if payload.config_json is not None:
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
        caller_id = payload.caller_id.strip() if payload.caller_id else ""
        if not caller_id and payload.carrier == "twilio":
            sid = str(
                payload.auth_credentials.get("account_sid")
                or payload.auth_credentials.get("twilio_account_sid")
                or ""
            )
            token = str(
                payload.auth_credentials.get("auth_token")
                or payload.auth_credentials.get("twilio_auth_token")
                or ""
            )
            if sid and token:
                from app.services.telephony_service import detect_twilio_phone_number

                detected = await detect_twilio_phone_number(sid, token)
                if detected:
                    caller_id = detected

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
