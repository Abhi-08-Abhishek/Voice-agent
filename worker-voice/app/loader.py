from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from cryptography.fernet import Fernet
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import WorkerSettings
from app.providers.errors import ProviderConfigurationError


@dataclass(kw_only=True)
class KnowledgeLinkProfile:
    """Authorized knowledge collection attached to the voice agent."""

    knowledge_source_id: uuid.UUID
    knowledge_source_name: str
    embedding_model: str
    top_k: int = 4
    min_score: float = 0.15


@dataclass(kw_only=True)
class ToolPermissionProfile:
    """Authorized MCP/CRM tool rule with approval policy and decrypted connection details."""

    permission_id: uuid.UUID
    provider_config_id: uuid.UUID | None
    provider_key: str
    provider_name: str
    tool_name: str
    approval_policy: str
    allowed_args_schema: dict[str, Any] = field(default_factory=dict)
    timeout_ms: int = 5000
    endpoint_url: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    transport: str = "sse"


@dataclass(kw_only=True)
class AgentRuntimeProfile:
    """Hydrated database-driven configuration for a single LiveKit voice session."""

    call_session_id: uuid.UUID
    organization_id: uuid.UUID
    agent_id: uuid.UUID
    agent_version_id: uuid.UUID
    agent_name: str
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
    call_timeout_seconds: int = 30
    max_duration_seconds: int = 900

    embedding_api_key: str = ""
    composio_api_key: str = ""
    knowledge_links: list[KnowledgeLinkProfile] = field(default_factory=list)
    tool_permissions: list[ToolPermissionProfile] = field(default_factory=list)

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
            "ENCRYPTION_KEY is required in worker-voice to decrypt tenant provider credentials"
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
    pkey = provider_key.strip().lower()
    if provider_id is not None:
        row = (
            await session.execute(
                text(
                    "SELECT provider_key, encrypted_credentials, config_json, is_active "
                    "FROM provider_configurations "
                    "WHERE id = :pid AND organization_id = :org_id AND LOWER(provider_key) = :pkey"
                ),
                {"pid": str(provider_id), "org_id": str(organization_id), "pkey": pkey},
            )
        ).mappings().first()
        if row and row["is_active"]:
            creds = _decrypt_credentials(row["encrypted_credentials"], settings.encryption_key)
            api_key = str(creds.get("api_key", "")).strip()
            if api_key:
                return api_key, _decode_json(row["config_json"], {})

    # Auto-resolve from organization's provider_configurations if provider_id wasn't explicitly linked or mismatched provider_key
    row = (
        await session.execute(
            text(
                "SELECT id, provider_key, encrypted_credentials, config_json, is_active "
                "FROM provider_configurations "
                "WHERE organization_id = :org_id AND LOWER(provider_key) = :pkey AND is_active = true "
                "ORDER BY is_default DESC, created_at DESC"
            ),
            {"pkey": pkey, "org_id": str(organization_id)},
        )
    ).mappings().first()
    if row:
        creds = _decrypt_credentials(row["encrypted_credentials"], settings.encryption_key)
        api_key = str(creds.get("api_key", "")).strip()
        if api_key:
            return api_key, _decode_json(row["config_json"], {})

    raise ProviderConfigurationError(
        f"No API key configured for '{provider_key}'. Please configure an API token for '{provider_key}' in Dashboard Settings -> AI Providers."
    )


class ProfileLoader:
    """Loads CallSession & AgentVersion runtime profiles from PostgreSQL/SQLite."""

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
            ).mappings().first()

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
            tool_permissions = await self._load_tool_permissions(
                session, organization_id=organization_id, agent_id=agent_id
            )

            call_direction = "webrtc_sandbox"
            remote_phone: str | None = None
            local_sip_number: str | None = None
            lead_id: uuid.UUID | None = None
            sip_call_id: str | None = None
            campaign_id: uuid.UUID | None = None
            campaign_instructions: str | None = None
            try:
                call_row = (
                    await session.execute(
                        text(
                            "SELECT direction, from_number, to_number, lead_id, sip_call_id "
                            "FROM call_sessions WHERE id = :cid AND organization_id = :org_id"
                        ),
                        {"cid": str(call_session_id), "org_id": str(organization_id)},
                    )
                ).mappings().first()
                if call_row:
                    call_direction = str(call_row.get("direction") or "webrtc_sandbox")
                    from_n = call_row.get("from_number")
                    to_n = call_row.get("to_number")
                    if call_direction == "inbound":
                        remote_phone = str(from_n) if from_n else None
                        local_sip_number = str(to_n) if to_n else None
                    elif call_direction == "outbound":
                        remote_phone = str(to_n) if to_n else None
                        local_sip_number = str(from_n) if from_n else None
                    if call_row.get("lead_id"):
                        lead_id = uuid.UUID(str(call_row["lead_id"]))
                    if call_row.get("sip_call_id"):
                        sip_call_id = str(call_row["sip_call_id"])
            except Exception:
                # Minimal unit test schemas omit SIP columns cleanly
                pass

            try:
                camp_id_row = (
                    await session.execute(
                        text(
                            "SELECT campaign_id FROM call_sessions "
                            "WHERE id = :cid AND organization_id = :org_id"
                        ),
                        {"cid": str(call_session_id), "org_id": str(organization_id)},
                    )
                ).mappings().first()
                if camp_id_row and camp_id_row.get("campaign_id"):
                    campaign_id = uuid.UUID(str(camp_id_row["campaign_id"]))
                    camp_row = (
                        await session.execute(
                            text(
                                "SELECT objective, campaign_instructions "
                                "FROM campaigns "
                                "WHERE id = :camp_id AND organization_id = :org_id"
                            ),
                            {
                                "camp_id": str(campaign_id),
                                "org_id": str(organization_id),
                            },
                        )
                    ).mappings().first()
                    if camp_row:
                        parts = [
                            str(camp_row.get("objective") or "").strip(),
                            str(camp_row.get("campaign_instructions") or "").strip(),
                        ]
                        joined = "\n".join(p for p in parts if p)
                        campaign_instructions = joined or None
            except Exception:
                # Minimal unit test schemas omit campaign columns cleanly
                pass

            composio_api_key = await self._load_composio_api_key(
                session, organization_id=organization_id
            )

            caller_memory_context = await self._load_caller_memory_context(
                session,
                organization_id=organization_id,
                lead_id=lead_id,
                remote_phone=remote_phone,
            )

            return AgentRuntimeProfile(
                call_session_id=call_session_id,
                organization_id=organization_id,
                agent_id=agent_id,
                agent_version_id=agent_version_id,
                agent_name=str(row["agent_name"]),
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
                call_timeout_seconds=int(row["call_timeout_seconds"]),
                max_duration_seconds=int(row["max_duration_seconds"]),
                embedding_api_key=embedding_api_key,
                composio_api_key=composio_api_key,
                knowledge_links=knowledge_links,
                tool_permissions=tool_permissions,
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
            await session.execute(
                text(
                    "SELECT encrypted_credentials FROM provider_configurations "
                    "WHERE organization_id = :org_id AND category = 'llm' "
                    "AND provider_key = 'openai' AND is_active = TRUE "
                    "ORDER BY is_default DESC LIMIT 1"
                ),
                {"org_id": str(organization_id)},
            )
        ).mappings().first()
        if row:
            creds = _decrypt_credentials(
                row["encrypted_credentials"], self._settings.encryption_key
            )
            key = str(creds.get("api_key", "")).strip()
            if key:
                return key
        return ""

    async def _load_composio_api_key(
        self,
        session: AsyncSession,
        *,
        organization_id: uuid.UUID,
    ) -> str:
        row = (
            await session.execute(
                text(
                    "SELECT encrypted_credentials FROM provider_configurations "
                    "WHERE organization_id = :org_id AND category = 'composio' "
                    "AND is_active = TRUE "
                    "ORDER BY is_default DESC LIMIT 1"
                ),
                {"org_id": str(organization_id)},
            )
        ).mappings().first()
        if row:
            ciphertext = str(row["encrypted_credentials"]).strip()
            if ciphertext:
                try:
                    raw = Fernet(self._settings.encryption_key.encode("ascii")).decrypt(
                        ciphertext.encode("ascii")
                    ).decode("utf-8")
                    try:
                        parsed = json.loads(raw)
                        if isinstance(parsed, dict):
                            return str(parsed.get("api_key") or raw).strip()
                    except Exception:
                        pass
                    return raw.strip()
                except Exception:
                    return ""
        return ""

    async def _load_caller_memory_context(
        self,
        session: AsyncSession,
        *,
        organization_id: uuid.UUID,
        lead_id: uuid.UUID | None,
        remote_phone: str | None,
    ) -> str:
        if not lead_id and not remote_phone:
            return ""

        sections: list[str] = []
        try:
            # 1. Profile facts
            profiles = (
                await session.execute(
                    text(
                        "SELECT key, value FROM lead_memory_profiles "
                        "WHERE organization_id = :org_id AND (lead_id = :lid OR phone_e164 = :phone) "
                        "ORDER BY key LIMIT 6"
                    ),
                    {
                        "org_id": str(organization_id),
                        "lid": str(lead_id) if lead_id else None,
                        "phone": remote_phone,
                    },
                )
            ).mappings().all()
            if profiles:
                p_items = [f"{p['key']}: {p['value']}" for p in profiles]
                sections.append(f"• Known Caller Profile: {'; '.join(p_items)}")

            # 2. Commercial deal progress
            if lead_id:
                deal = (
                    await session.execute(
                        text(
                            "SELECT stage, goals, blockers FROM lead_memory_deals "
                            "WHERE organization_id = :org_id AND lead_id = :lid"
                        ),
                        {"org_id": str(organization_id), "lid": str(lead_id)},
                    )
                ).mappings().first()
                if deal:
                    goals = _decode_json(deal.get("goals"), [])
                    blockers = _decode_json(deal.get("blockers"), [])
                    deal_info = f"Stage: {deal['stage']}"
                    if goals:
                        deal_info += f" | Goals: {', '.join(goals[:3])}"
                    if blockers:
                        deal_info += f" | Blockers: {', '.join(blockers[:2])}"
                    sections.append(f"• Active Opportunity: {deal_info}")

            # 3. Recent Call Episodes (last 2)
            episodes = (
                await session.execute(
                    text(
                        "SELECT episode_date, customer_sentiment, summary, commitments_made FROM lead_memory_episodics "
                        "WHERE organization_id = :org_id AND (lead_id = :lid OR phone_e164 = :phone) "
                        "ORDER BY episode_date DESC, created_at DESC LIMIT 2"
                    ),
                    {
                        "org_id": str(organization_id),
                        "lid": str(lead_id) if lead_id else None,
                        "phone": remote_phone,
                    },
                )
            ).mappings().all()
            if episodes:
                ep_lines = []
                for ep in episodes:
                    ep_summary = (
                        f"[{ep['episode_date']}] ({str(ep['customer_sentiment']).capitalize()}) "
                        f"{str(ep['summary'])[:150]}"
                    )
                    if ep.get("commitments_made"):
                        ep_summary += f" [Commitment: {str(ep['commitments_made'])[:80]}]"
                    ep_lines.append(f"  - {ep_summary}")
                sections.append("• Prior Call History:\n" + "\n".join(ep_lines))

            # 4. Long-term semantic knowledge facts
            semantics = (
                await session.execute(
                    text(
                        "SELECT content FROM lead_memory_semantics "
                        "WHERE organization_id = :org_id AND is_active = TRUE "
                        "AND (lead_id = :lid OR phone_e164 = :phone) "
                        "ORDER BY created_at DESC LIMIT 3"
                    ),
                    {
                        "org_id": str(organization_id),
                        "lid": str(lead_id) if lead_id else None,
                        "phone": remote_phone,
                    },
                )
            ).scalars().all()
            if semantics:
                k_lines = [f"  - {str(c)}" for c in semantics]
                sections.append("• Recalled Knowledge:\n" + "\n".join(k_lines))

        except Exception:
            pass

        if not sections:
            return ""

        return (
            "### PERSISTENT CALLER MEMORY (Context from previous interactions):\n"
            + "\n".join(sections)
            + "\n\nUse this memory naturally without sounding robotic. Do not re-ask questions they already answered."
        )

    async def _load_knowledge_links(
        self,
        session: AsyncSession,
        *,
        organization_id: uuid.UUID,
        agent_id: uuid.UUID,
    ) -> list[KnowledgeLinkProfile]:
        rows = (
            await session.execute(
                text(
                    "SELECT aks.knowledge_source_id, aks.top_k, aks.min_score, "
                    "ks.name AS source_name, ks.embedding_model "
                    "FROM agent_knowledge_sources aks "
                    "JOIN knowledge_sources ks ON ks.id = aks.knowledge_source_id "
                    "WHERE aks.organization_id = :org_id AND aks.agent_id = :agent_id "
                    "AND ks.organization_id = :org_id AND ks.status = 'active'"
                ),
                {"org_id": str(organization_id), "agent_id": str(agent_id)},
            )
        ).mappings().all()
        return [
            KnowledgeLinkProfile(
                knowledge_source_id=uuid.UUID(str(r["knowledge_source_id"])),
                knowledge_source_name=str(r["source_name"]),
                embedding_model=str(r["embedding_model"]),
                top_k=int(r["top_k"]),
                min_score=float(r["min_score"]),
            )
            for r in rows
        ]

    async def _load_tool_permissions(
        self,
        session: AsyncSession,
        *,
        organization_id: uuid.UUID,
        agent_id: uuid.UUID,
    ) -> list[ToolPermissionProfile]:
        rows = (
            await session.execute(
                text(
                    "SELECT atp.id AS permission_id, atp.provider_config_id, atp.tool_name, "
                    "atp.approval_policy, atp.allowed_args_schema_json, atp.timeout_ms, "
                    "pc.category, pc.provider_key, pc.name AS provider_name, "
                    "pc.encrypted_credentials, pc.config_json, pc.is_active "
                    "FROM agent_tool_permissions atp "
                    "JOIN provider_configurations pc ON pc.id = atp.provider_config_id "
                    "WHERE atp.organization_id = :org_id AND atp.agent_id = :agent_id "
                    "AND atp.is_enabled = TRUE AND atp.approval_policy != 'disabled' "
                    "AND pc.organization_id = :org_id AND pc.is_active = TRUE"
                ),
                {"org_id": str(organization_id), "agent_id": str(agent_id)},
            )
        ).mappings().all()

        results: list[ToolPermissionProfile] = []
        for r in rows:
            creds = _decrypt_credentials(r["encrypted_credentials"], self._settings.encryption_key)
            cfg = _decode_json(r["config_json"], {})
            token = str(creds.get("api_key") or creds.get("bearer_token") or "").strip()
            headers: dict[str, str] = {}
            if isinstance(creds.get("headers"), dict):
                for hk, hv in creds["headers"].items():
                    headers[str(hk)] = str(hv)

            endpoint_url = str(creds.get("endpoint_url") or cfg.get("endpoint_url") or "").strip()
            category = str(r.get("category") or "").lower()

            if category == "composio" or token.startswith("ck_") or (not endpoint_url and "composio" in str(r["provider_name"]).lower()):
                endpoint_url = "https://connect.composio.dev/mcp"
                headers["x-consumer-api-key"] = token
                headers["Accept"] = "application/json, text/event-stream"
                transport = "streamable_http"
            elif not endpoint_url:
                continue
            else:
                if token and "authorization" not in {k.lower() for k in headers}:
                    headers["Authorization"] = f"Bearer {token}"
                if "accept" not in {k.lower() for k in headers}:
                    headers["Accept"] = "application/json, text/event-stream"

                configured_transport = str(cfg.get("transport") or "auto").lower()
                if configured_transport in {"sse", "streamable_http"}:
                    transport = configured_transport
                elif urlparse(endpoint_url).path.lower().rstrip("/").endswith("/mcp"):
                    transport = "streamable_http"
                else:
                    transport = "sse"

            results.append(
                ToolPermissionProfile(
                    permission_id=uuid.UUID(str(r["permission_id"])),
                    provider_config_id=uuid.UUID(str(r["provider_config_id"])),
                    provider_key=str(r["provider_key"]),
                    provider_name=str(r["provider_name"]),
                    tool_name=str(r["tool_name"]),
                    approval_policy=str(r["approval_policy"]),
                    allowed_args_schema=_decode_json(r["allowed_args_schema_json"], {}),
                    timeout_ms=int(r["timeout_ms"]),
                    endpoint_url=endpoint_url,
                    headers=headers,
                    transport=transport,
                )
            )
        return results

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
        from datetime import UTC, datetime

        meta = metadata or {}
        now = datetime.now(UTC)

        async with self._factory() as session:
            existing = (
                await session.execute(
                    text(
                        "SELECT id, organization_id, agent_version_id, language_detected "
                        "FROM call_sessions WHERE livekit_room_name = :room LIMIT 1"
                    ),
                    {"room": room_name},
                )
            ).mappings().first()
            if existing:
                return (
                    uuid.UUID(str(existing["id"])),
                    uuid.UUID(str(existing["organization_id"])),
                    uuid.UUID(str(existing["agent_version_id"])),
                    str(existing["language_detected"])
                    if existing.get("language_detected")
                    else None,
                )

            trunk_row = None
            if meta.get("telephony_trunk_id"):
                trunk_row = (
                    await session.execute(
                        text(
                            "SELECT id, organization_id, caller_id, config_json "
                            "FROM telephony_trunks "
                            "WHERE id = :tid AND is_active = TRUE LIMIT 1"
                        ),
                        {"tid": str(meta["telephony_trunk_id"])},
                    )
                ).mappings().first()

            if not trunk_row and sip_trunk_id:
                candidates = (
                    await session.execute(
                        text(
                            "SELECT id, organization_id, livekit_trunk_id, caller_id, config_json "
                            "FROM telephony_trunks "
                            "WHERE is_active = TRUE AND direction IN ('inbound', 'both')"
                        )
                    )
                ).mappings().all()
                for c in candidates:
                    cfg = _decode_json(c["config_json"], {})
                    if (
                        c["livekit_trunk_id"] == sip_trunk_id
                        or cfg.get("livekit_inbound_trunk_id") == sip_trunk_id
                    ):
                        trunk_row = c
                        break

            if not trunk_row and called_number:
                trunk_row = (
                    await session.execute(
                        text(
                            "SELECT id, organization_id, caller_id, config_json "
                            "FROM telephony_trunks "
                            "WHERE is_active = TRUE AND direction IN ('inbound', 'both') "
                            "AND caller_id = :num ORDER BY created_at DESC LIMIT 1"
                        ),
                        {"num": called_number},
                    )
                ).mappings().first()

            if not trunk_row:
                return None

            org_id = uuid.UUID(str(trunk_row["organization_id"]))
            trunk_id = uuid.UUID(str(trunk_row["id"]))
            trunk_cfg = _decode_json(trunk_row["config_json"], {})
            target_agent_id = meta.get("agent_id") or trunk_cfg.get("inbound_agent_id")

            agent_row = None
            if target_agent_id:
                agent_row = (
                    await session.execute(
                        text(
                            "SELECT id, active_version_id FROM agents "
                            "WHERE id = :aid AND organization_id = :org_id "
                            "AND deleted_at IS NULL AND active_version_id IS NOT NULL LIMIT 1"
                        ),
                        {"aid": str(target_agent_id), "org_id": str(org_id)},
                    )
                ).mappings().first()
            if not agent_row:
                agent_row = (
                    await session.execute(
                        text(
                            "SELECT id, active_version_id FROM agents "
                            "WHERE organization_id = :org_id AND deleted_at IS NULL "
                            "AND active_version_id IS NOT NULL "
                            "ORDER BY created_at DESC LIMIT 1"
                        ),
                        {"org_id": str(org_id)},
                    )
                ).mappings().first()

            if not agent_row:
                return None

            agent_id = uuid.UUID(str(agent_row["id"]))
            agent_version_id = uuid.UUID(str(agent_row["active_version_id"]))

            lead_id: uuid.UUID | None = None
            lead_lang: str | None = meta.get("language_override")
            if caller_phone:
                lead_row = (
                    await session.execute(
                        text(
                            "SELECT id, preferred_language FROM leads "
                            "WHERE organization_id = :org_id AND phone_e164 = :phone "
                            "AND deleted_at IS NULL LIMIT 1"
                        ),
                        {"org_id": str(org_id), "phone": caller_phone},
                    )
                ).mappings().first()
                if lead_row:
                    lead_id = uuid.UUID(str(lead_row["id"]))
                    lead_lang = lead_lang or (
                        str(lead_row["preferred_language"])
                        if lead_row.get("preferred_language")
                        else None
                    )

            call_id = uuid.uuid4()
            await session.execute(
                text(
                    "INSERT INTO call_sessions "
                    "(id, organization_id, agent_id, agent_version_id, lead_id, "
                    "telephony_trunk_id, direction, livekit_room_name, sip_call_id, "
                    "from_number, to_number, language_detected, current_stage, status, "
                    "started_at, created_at, updated_at) "
                    "VALUES (:id, :org_id, :aid, :avid, :lid, :tid, 'inbound', :room, :scid, "
                    ":from_n, :to_n, :lang, 'INTRODUCTION', 'initiated', :now, :now, :now)"
                ),
                {
                    "id": str(call_id),
                    "org_id": str(org_id),
                    "aid": str(agent_id),
                    "avid": str(agent_version_id),
                    "lid": str(lead_id) if lead_id else None,
                    "tid": str(trunk_id),
                    "room": room_name,
                    "scid": sip_call_id,
                    "from_n": caller_phone,
                    "to_n": called_number or trunk_row["caller_id"],
                    "lang": lead_lang,
                    "now": now,
                },
            )
            await session.commit()
            return call_id, org_id, agent_version_id, lead_lang

    async def close(self) -> None:
        if self._owns_engine:
            await self._engine.dispose()
