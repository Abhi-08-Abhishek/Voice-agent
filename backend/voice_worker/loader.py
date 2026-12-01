from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from typing import Any

from cryptography.fernet import Fernet
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from voice_worker.config import WorkerSettings
from voice_worker.providers.errors import ProviderConfigurationError


@dataclass(kw_only=True)
class KnowledgeLinkProfile:
    """Authorized knowledge collection attached to the voice agent."""

    knowledge_source_id: uuid.UUID
    knowledge_source_name: str
    embedding_model: str
    storage_mode: str = "vector"
    top_k: int = 4
    min_score: float = 0.15


@dataclass(kw_only=True)
class AgentRuntimeProfile:
    """Hydrated database-driven configuration for a single LiveKit voice session."""

    call_session_id: uuid.UUID
    organization_id: uuid.UUID
    agent_id: uuid.UUID
    agent_version_id: uuid.UUID
    agent_name: str
    timezone_name: str
    engine_mode: str
    system_instructions: str
    sales_objective: str
    greeting_message: str
    conversation_rules: list[str]
    supported_languages: list[str]
    language_override: str | None

    stt_provider_key: str
    stt_model: str
    stt_api_key: str
    stt_config: dict[str, Any] = field(default_factory=dict)

    tts_provider_key: str
    tts_model: str
    voice_id: str
    speaking_speed: float
    tts_api_key: str
    tts_config: dict[str, Any] = field(default_factory=dict)

    llm_provider_key: str
    llm_model: str
    temperature: float
    llm_api_key: str
    llm_config: dict[str, Any] = field(default_factory=dict)

    workflow_stages: list[dict[str, Any]] = field(default_factory=list)
    qualification_schema: list[dict[str, Any]] = field(default_factory=list)
    handoff_rules: dict[str, Any] = field(default_factory=dict)
    fallback_behavior: dict[str, Any] = field(default_factory=dict)
    call_timeout_seconds: int = 30
    max_duration_seconds: int = 900

    embedding_api_key: str = ""
    knowledge_links: list[KnowledgeLinkProfile] = field(default_factory=list)

    call_direction: str = "webrtc_sandbox"
    remote_phone: str | None = None
    local_sip_number: str | None = None
    lead_id: uuid.UUID | None = None
    sip_call_id: str | None = None
    campaign_id: uuid.UUID | None = None
    campaign_instructions: str | None = None
    caller_memory_context: str = ""


def _decode_json(value: Any, default: Any) -> Any:
    if value is None:
        return default
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return default
    return value


def _decrypt_credentials(ciphertext: str, encryption_key: str) -> dict[str, Any]:
    if not encryption_key:
        raise ProviderConfigurationError(
            "ENCRYPTION_KEY is required in the voice worker to decrypt tenant provider credentials"
        )
    raw = Fernet(encryption_key.encode("ascii")).decrypt(ciphertext.encode("ascii"))
    parsed = json.loads(raw.decode("utf-8"))
    if not isinstance(parsed, dict):
        raise ProviderConfigurationError("Decrypted provider credentials payload is invalid")
    return parsed


async def _resolve_provider_credentials(
    session: AsyncSession,
    *,
    organization_id: uuid.UUID,
    provider_id: Any,
    provider_key: str,
    settings: WorkerSettings,
) -> tuple[str, dict[str, Any]]:
    """Load and decrypt organization provider credentials configured from the dashboard."""
    if provider_id is None:
        raise ProviderConfigurationError("Select a saved provider configuration for this agent")
    row = (
        (
            await session.execute(
                text(
                    "SELECT encrypted_credentials, config_json FROM provider_configurations "
                    "WHERE id = :pid AND organization_id = :org_id "
                    "AND provider_key = :key AND is_active = true"
                ),
                {"pid": provider_id, "org_id": organization_id, "key": provider_key},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise ProviderConfigurationError(
            "The selected provider is unavailable, inactive, or mismatched"
        )
    creds = _decrypt_credentials(row["encrypted_credentials"], settings.encryption_key)
    config = _decode_json(row["config_json"], {})
    if creds.get("service_account"):
        config["credentials_info"] = creds["service_account"]
    api_key = str(creds.get("api_key") or "").strip()
    if not api_key and not config.get("credentials_info"):
        raise ProviderConfigurationError("The selected provider credentials are incomplete")
    return api_key, config


class ProfileLoader:
    """Loads CallSession & AgentVersion runtime profiles from PostgreSQL."""

    def __init__(self, settings: WorkerSettings, engine: AsyncEngine | None = None) -> None:
        self._settings = settings
        self._engine = engine or create_async_engine(settings.database_url)
        self._owns_engine = engine is None
        self._factory = async_sessionmaker(
            bind=self._engine, class_=AsyncSession, expire_on_commit=False
        )

    async def load_for_call_session(
        self,
        *,
        call_session_id: uuid.UUID,
        organization_id: uuid.UUID,
        agent_version_id: uuid.UUID,
        language_override: str | None = None,
    ) -> AgentRuntimeProfile:
        async with self._factory() as session:
            row = (
                (
                    await session.execute(
                        text(
                            "SELECT a.id AS agent_id, a.name AS agent_name, av.* "
                            "FROM agent_versions av "
                            "JOIN agents a ON a.id = av.agent_id "
                            "WHERE av.id = :ver_id AND av.organization_id = :org_id "
                            "AND a.deleted_at IS NULL"
                        ),
                        {"ver_id": str(agent_version_id), "org_id": str(organization_id)},
                    )
                )
                .mappings()
                .first()
            )

            if not row:
                raise ProviderConfigurationError(
                    f"AgentVersion {agent_version_id} not found for organization {organization_id}"
                )

            engine_mode = str(row["engine_mode"])
            llm_api_key, llm_cfg = await _resolve_provider_credentials(
                session,
                organization_id=organization_id,
                provider_id=row["llm_provider_id"],
                provider_key=row["llm_provider_key"],
                settings=self._settings,
            )

            stt_api_key = ""
            stt_cfg: dict[str, Any] = {}
            tts_api_key = ""
            tts_cfg: dict[str, Any] = {}
            if engine_mode == "cascaded":
                stt_api_key, stt_cfg = await _resolve_provider_credentials(
                    session,
                    organization_id=organization_id,
                    provider_id=row["stt_provider_id"],
                    provider_key=row["stt_provider_key"],
                    settings=self._settings,
                )
                tts_api_key, tts_cfg = await _resolve_provider_credentials(
                    session,
                    organization_id=organization_id,
                    provider_id=row["tts_provider_id"],
                    provider_key=row["tts_provider_key"],
                    settings=self._settings,
                )

            agent_id = uuid.UUID(str(row["agent_id"]))
            embedding_api_key = await self._resolve_embedding_key(
                session, organization_id=organization_id
            )
            knowledge_links = await self._load_knowledge_links(
                session, organization_id=organization_id, agent_id=agent_id
            )
            from sqlalchemy import select

            from app.db.models.call import CallSession
            from app.db.models.crm import Campaign

            call = await session.get(CallSession, call_session_id)
            if (
                call is None
                or call.organization_id != organization_id
                or call.agent_version_id != agent_version_id
            ):
                raise ProviderConfigurationError(
                    "Call identity does not match this tenant and agent version"
                )
            if call.termination_reason in {"data_erased", "data_expired"}:
                raise ProviderConfigurationError("Call data has been erased")
            call_direction = call.direction
            remote_phone = (
                call.to_number
                if call_direction == "outbound"
                else call.from_number
                if call_direction == "inbound"
                else None
            )
            local_sip_number = call.from_number if call_direction == "outbound" else call.to_number
            lead_id, sip_call_id, campaign_id = call.lead_id, call.sip_call_id, call.campaign_id
            campaign_instructions = None
            if campaign_id:
                campaign = await session.scalar(
                    select(Campaign).where(
                        Campaign.id == campaign_id, Campaign.organization_id == organization_id
                    )
                )
                if campaign is None:
                    raise ProviderConfigurationError("The call's campaign is unavailable")
                campaign_instructions = "\n".join(
                    value for value in [campaign.objective, campaign.campaign_instructions] if value
                )

            caller_memory_context = await self._load_caller_memory_context(
                session,
                organization_id=organization_id,
                lead_id=lead_id,
                remote_phone=remote_phone,
            )

            from app.repositories.call_repo import CallRepository

            timezone_name = await CallRepository(session).get_timezone(organization_id, lead_id)
            return AgentRuntimeProfile(
                call_session_id=call_session_id,
                organization_id=organization_id,
                agent_id=agent_id,
                agent_version_id=agent_version_id,
                agent_name=str(row["agent_name"]),
                timezone_name=timezone_name,
                engine_mode=engine_mode,
                system_instructions=str(row["system_instructions"]),
                sales_objective=str(row["sales_objective"]),
                greeting_message=str(row["greeting_message"]),
                conversation_rules=_decode_json(row["conversation_rules_json"], []),
                supported_languages=_decode_json(row["supported_languages"], ["en"]),
                language_override=language_override,
                stt_provider_key=str(row["stt_provider_key"]),
                stt_model=str(row["stt_model"]),
                stt_api_key=stt_api_key,
                stt_config=stt_cfg,
                tts_provider_key=str(row["tts_provider_key"]),
                tts_model=str(row["tts_model"]),
                voice_id=str(row["voice_id"]),
                speaking_speed=float(row["speaking_speed"]),
                tts_api_key=tts_api_key,
                tts_config=tts_cfg,
                llm_provider_key=str(row["llm_provider_key"]),
                llm_model=str(row["llm_model"]),
                temperature=float(row["temperature"]),
                llm_api_key=llm_api_key,
                llm_config=llm_cfg,
                workflow_stages=_decode_json(row["workflow_stages_json"], []),
                qualification_schema=_decode_json(row["qualification_schema_json"], []),
                handoff_rules=_decode_json(row["handoff_rules_json"], {}),
                fallback_behavior=_decode_json(row.get("fallback_behavior_json"), {}),
                call_timeout_seconds=int(row["call_timeout_seconds"]),
                max_duration_seconds=int(row["max_duration_seconds"]),
                embedding_api_key=embedding_api_key,
                knowledge_links=knowledge_links,
                call_direction=call_direction,
                remote_phone=remote_phone,
                local_sip_number=local_sip_number,
                lead_id=lead_id,
                sip_call_id=sip_call_id,
                campaign_id=campaign_id,
                campaign_instructions=campaign_instructions,
                caller_memory_context=caller_memory_context,
            )

    async def _resolve_embedding_key(
        self, session: AsyncSession, *, organization_id: uuid.UUID
    ) -> str:
        row = (
            (
                await session.execute(
                    text(
                        "SELECT encrypted_credentials FROM provider_configurations "
                        "WHERE organization_id = :org_id AND category = 'llm' "
                        "AND provider_key = 'openai' AND is_active = TRUE "
                        "ORDER BY is_default DESC LIMIT 1"
                    ),
                    {"org_id": str(organization_id)},
                )
            )
            .mappings()
            .first()
        )
        if row:
            creds = _decrypt_credentials(
                row["encrypted_credentials"], self._settings.encryption_key
            )
            key = str(creds.get("api_key", "")).strip()
            if key:
                return key
        return ""

    async def _load_caller_memory_context(
        self,
        session: AsyncSession,
        *,
        organization_id: uuid.UUID,
        lead_id: uuid.UUID | None,
        remote_phone: str | None,
    ) -> str:
        from app.core.config import get_settings
        from app.services.memory_service import MemoryService

        return await MemoryService(session, get_settings()).build_caller_context(
            organization_id,
            lead_id=lead_id,
            phone_e164=remote_phone,
        )

    async def _load_knowledge_links(
        self,
        session: AsyncSession,
        *,
        organization_id: uuid.UUID,
        agent_id: uuid.UUID,
    ) -> list[KnowledgeLinkProfile]:
        rows = (
            (
                await session.execute(
                    text(
                        "SELECT aks.knowledge_source_id, aks.top_k, aks.min_score, "
                        "ks.name AS source_name, ks.embedding_model, ks.storage_mode "
                        "FROM agent_knowledge_sources aks "
                        "JOIN knowledge_sources ks ON ks.id = aks.knowledge_source_id "
                        "WHERE aks.organization_id = :org_id AND aks.agent_id = :agent_id "
                        "AND ks.organization_id = :org_id AND ks.status = 'active'"
                    ),
                    {"org_id": str(organization_id), "agent_id": str(agent_id)},
                )
            )
            .mappings()
            .all()
        )
        return [
            KnowledgeLinkProfile(
                knowledge_source_id=uuid.UUID(str(r["knowledge_source_id"])),
                knowledge_source_name=str(r["source_name"]),
                embedding_model=str(r["embedding_model"]),
                storage_mode=str(r.get("storage_mode") or "vector"),
                top_k=int(r["top_k"]),
                min_score=float(r["min_score"]),
            )
            for r in rows
        ]

    async def resolve_inbound_sip_context(
        self,
        *,
        room_name: str,
        sip_trunk_id: str | None = None,
        called_number: str | None = None,
        caller_phone: str | None = None,
        sip_call_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID, str | None] | None:
        """Resolve or create an inbound CallSession when LiveKit SIP dispatches an inbound call."""
        from app.core.config import get_settings
        from app.services.telephony_service import TelephonyService

        async with self._factory() as session:
            call = await TelephonyService(session, get_settings()).resolve_inbound_session(
                room_name=room_name,
                sip_trunk_id=sip_trunk_id,
                called_number=called_number,
                caller_phone=caller_phone,
                sip_call_id=sip_call_id,
                metadata=metadata,
            )
            if call is None:
                return None
            return call.id, call.organization_id, call.agent_version_id, call.language_detected

    async def close(self) -> None:
        if self._owns_engine:
            await self._engine.dispose()
