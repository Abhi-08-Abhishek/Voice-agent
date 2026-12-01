from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import jsonschema
import structlog
from mcp import ClientSession
from mcp.client.sse import sse_client
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from agent_core.constants import SalesStage
from agent_core.dates import parse_appointment_datetime
from agent_core.guardrails import GuardrailConfig, sanitize_untrusted_text
from agent_core.mcp_helpers import (
    extract_mcp_result_text,
    is_composio_consumer_key,
    resolve_mcp_connection_details,
)
from agent_core.workflow import SalesConversationState
from app.core.config import Settings
from app.core.security import SecretCipher
from app.db.models.agent import AgentToolPermission, AgentVersion
from app.db.models.call import (
    CallAppointment,
    CallQualification,
    CallSession,
    ToolExecution,
)
from app.db.models.provider import ProviderConfiguration
from app.repositories.call_repo import CallRepository
from app.repositories.provider_repo import ProviderRepository
from app.repositories.tool_repo import ToolPermissionRepository
from app.schemas.knowledge import KnowledgeGraphMatchOut
from app.services.knowledge_service import KnowledgeService
from app.services.llm_client import ExecutedToolRecord
from app.services.memory_service import MemoryService

logger = structlog.get_logger(__name__)

ToolRunner = Callable[[dict[str, Any]], Awaitable[str]]


def _sanitize_parameters_schema(raw_schema: Any) -> dict[str, Any]:
    """Normalize tool parameter schemas for OpenAI/Groq/Gemini tool-calling compatibility."""
    if not isinstance(raw_schema, dict):
        return {"type": "object", "properties": {}}
    schema = dict(raw_schema)
    schema.setdefault("type", "object")
    if schema.get("type") == "object" and "properties" not in schema:
        schema["properties"] = {}
    return schema


def _openai_tool(name: str, description: str, parameters: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description[:1024],
            "parameters": _sanitize_parameters_schema(parameters),
        },
    }


def _extract_mcp_text(result: Any) -> str:
    extracted = extract_mcp_result_text(result)
    if extracted["is_error"]:
        return json.dumps({"error": extracted["text"]}, ensure_ascii=False)
    return json.dumps({"ok": True, "result": extracted["text"]}, ensure_ascii=False)


class ChatToolRegistry:
    """Bind built-in, Composio, and MCP tools for sandbox and website chat."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        settings: Settings,
        organization_id: uuid.UUID,
        agent_id: uuid.UUID,
        call_session: CallSession,
        lead_id: uuid.UUID | None,
        phone_e164: str | None,
        kb_service: KnowledgeService,
        memory_service: MemoryService,
        guardrail_cfg: GuardrailConfig | None = None,
        include_builtin: bool = True,
    ) -> None:
        self._execution_lock = asyncio.Lock()
        self._include_builtin = include_builtin
        self._schemas: dict[str, dict[str, Any]] = {}
        self._provider_ids: dict[str, uuid.UUID | None] = {}
        self._session = session
        self._settings = settings
        self._org_id = organization_id
        self._agent_id = agent_id
        self._call_session = call_session
        self._lead_id = lead_id
        self._phone = phone_e164
        self._kb_service = kb_service
        self._memory_service = memory_service
        self._guardrail_cfg = guardrail_cfg
        self._call_repo = CallRepository(session)
        self._provider_repo = ProviderRepository(session)
        self._tool_repo = ToolPermissionRepository(session)
        self._cipher = SecretCipher(settings.encryption_key)
        self._stack = AsyncExitStack()

        self._tools: list[dict[str, Any]] = []
        self._runners: dict[str, tuple[str, ToolRunner]] = {}
        self.extra_graph_hits: list[KnowledgeGraphMatchOut] = []

    @property
    def openai_tools(self) -> list[dict[str, Any]]:
        return self._tools

    @property
    def tool_names(self) -> list[str]:
        return list(self._runners.keys())

    async def __aenter__(self) -> ChatToolRegistry:
        if self._include_builtin:
            self._register_builtin_tools()
        await self._bind_scoped_mcp_tools()
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self._stack.aclose()

    def _register(
        self,
        *,
        name: str,
        description: str,
        parameters: dict[str, Any],
        provider_type: str,
        runner: ToolRunner,
        provider_id: uuid.UUID | None = None,
    ) -> None:
        if name in self._runners:
            raise ValueError(f"Duplicate tool name '{name}'; grant it from one provider only")
        self._tools.append(_openai_tool(name, description, parameters))
        self._runners[name] = (provider_type, runner)
        self._schemas[name] = parameters
        self._provider_ids[name] = provider_id

    def _register_builtin_tools(self) -> None:
        async def _search_kb(args: dict[str, Any]) -> str:
            query = str(args.get("query") or "").strip()
            if not query:
                return json.dumps({"error": "query is required"})
            raw_max = args.get("max_price")
            raw_min = args.get("min_price")
            try:
                max_p = float(raw_max) if raw_max is not None else None
            except (TypeError, ValueError):
                max_p = None
            try:
                min_p = float(raw_min) if raw_min is not None else None
            except (TypeError, ValueError):
                min_p = None
            res = await self._kb_service.search_agent_knowledge(
                organization_id=self._org_id,
                agent_id=self._agent_id,
                query=query,
                top_k=5,
                max_price=max_p,
                min_price=min_p,
                category=str(args["category"]).strip() if args.get("category") else None,
                in_stock_only=bool(args.get("in_stock_only", False)),
            )
            self.extra_graph_hits.extend(res.graph_matches)
            return json.dumps(
                {
                    "retrieval_mode": res.retrieval_mode,
                    "vector_matches": [
                        {"filename": m.filename, "content": m.content, "score": m.score}
                        for m in res.matches
                    ],
                    "graph_entities": [
                        {
                            "name": g.name,
                            "type": g.entity_type,
                            "category": g.category,
                            "price": g.price,
                            "currency": g.currency,
                            "in_stock": g.in_stock,
                            "summary": g.summary,
                            "action_url": g.action_url,
                            "relations": [r.model_dump() for r in g.relations[:4]],
                        }
                        for g in res.graph_matches
                    ],
                },
                ensure_ascii=False,
            )

        self._register(
            name="search_knowledge_base",
            description="Search attached Vector and Neo4j Graph knowledge bases for products, "
            "prices, stock, recommendations, or policies.",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search terms or user question"},
                    "category": {"type": "string", "description": "Optional category filter"},
                    "max_price": {"type": "number", "description": "Optional maximum budget/price"},
                    "in_stock_only": {
                        "type": "boolean",
                        "description": "Filter in-stock items only",
                    },
                },
                "required": ["query"],
            },
            provider_type="internal:knowledge",
            runner=_search_kb,
        )

        async def _remember_pref(args: dict[str, Any]) -> str:
            key = str(args.get("preference_key") or "").strip()
            val = str(args.get("preference_value") or "").strip()
            cat = str(args.get("category") or "preference").strip().lower()
            if not key or not val:
                return json.dumps({"error": "preference_key and preference_value are required"})
            if not self._lead_id and not self._phone:
                return json.dumps(
                    {
                        "saved": False,
                        "error": "Persistent memory requires a verified caller identity.",
                    }
                )
            await self._memory_service.set_profile_fact(
                self._org_id,
                key,
                val,
                category=cat,
                lead_id=self._lead_id,
                phone_e164=self._phone,
            )
            return json.dumps({"saved": True, "key": key, "value": val})

        self._register(
            name="remember_caller_preference",
            description="Persist a customer preference, budget, size, or constraint into Tier 1 "
            "caller memory.",
            parameters={
                "type": "object",
                "properties": {
                    "preference_key": {"type": "string"},
                    "preference_value": {"type": "string"},
                    "category": {
                        "type": "string",
                        "enum": ["preference", "constraint", "identity", "qualification"],
                    },
                },
                "required": ["preference_key", "preference_value"],
            },
            provider_type="internal:memory",
            runner=_remember_pref,
        )

        async def _recall_past(args: dict[str, Any]) -> str:
            topic = str(args.get("topic") or "").strip()
            if not topic:
                return json.dumps({"matches": []})
            hits = await self._memory_service.search_semantic_memory(
                self._org_id,
                topic,
                lead_id=self._lead_id,
                phone_e164=self._phone,
                limit=3,
            )
            return json.dumps({"matches": hits}, ensure_ascii=False)

        self._register(
            name="recall_past_discussions",
            description="Search long-term Tier 2 semantic memory from previous conversations with "
            "this customer.",
            parameters={
                "type": "object",
                "properties": {"topic": {"type": "string"}},
                "required": ["topic"],
            },
            provider_type="internal:memory",
            runner=_recall_past,
        )

        async def _save_qual(args: dict[str, Any]) -> str:
            key = str(args.get("field_key") or "").strip()
            val = str(args.get("answer_value") or "").strip()
            if not key or not val:
                return json.dumps({"error": "field_key and answer_value are required"})
            qual = await self._call_repo.get_qualification(self._org_id, self._call_session.id)
            if not qual:
                qual = CallQualification(
                    call_session_id=self._call_session.id,
                    organization_id=self._org_id,
                    answers_json={},
                    score=0,
                    is_qualified=False,
                )
                self._session.add(qual)
            version = await self._session.get(AgentVersion, self._call_session.agent_version_id)
            state = SalesConversationState(
                qualification_schema=version.qualification_schema_json,
                collected_answers=dict(qual.answers_json or {}),
            )
            state.record_qualification_answer(key, val)
            qual.answers_json = state.collected_answers
            qual.is_qualified, qual.score = state.qualification_score()
            await self._session.flush()
            return json.dumps({"saved": True, "field_key": key, "score": qual.score})

        self._register(
            name="save_qualification_answer",
            description="Store a customer's structured qualification response (budget, timeline, "
            "size, team, etc.).",
            parameters={
                "type": "object",
                "properties": {
                    "field_key": {"type": "string"},
                    "answer_value": {"type": "string"},
                },
                "required": ["field_key", "answer_value"],
            },
            provider_type="internal:crm",
            runner=_save_qual,
        )

        async def _advance_stage(args: dict[str, Any]) -> str:
            stage = str(args.get("next_stage") or "").strip().upper()
            try:
                SalesStage(stage)
            except ValueError as exc:
                raise ValueError("Unsupported workflow stage") from exc
            version = await self._session.get(AgentVersion, self._call_session.agent_version_id)
            history = (
                await self._session.scalars(
                    select(ToolExecution.arguments_json).where(
                        ToolExecution.organization_id == self._org_id,
                        ToolExecution.call_session_id == self._call_session.id,
                        ToolExecution.tool_name == "advance_sales_stage",
                        ToolExecution.status == "success",
                    )
                )
            ).all()
            state = SalesConversationState(
                current_stage=SalesStage(self._call_session.current_stage),
                workflow_stages=version.workflow_stages_json,
                visited_stages={SalesStage(item["next_stage"].strip().upper()) for item in history},
            )
            state.transition_to(SalesStage(stage))
            self._call_session.current_stage = stage
            await self._session.flush()
            return json.dumps({"stage": self._call_session.current_stage})

        self._register(
            name="advance_sales_stage",
            description="Update the active conversation workflow stage (e.g. DISCOVERY, "
            "QUALIFICATION, CLOSING).",
            parameters={
                "type": "object",
                "properties": {"next_stage": {"type": "string"}},
                "required": ["next_stage"],
            },
            provider_type="internal:workflow",
            runner=_advance_stage,
        )

        async def _book_appt(args: dict[str, Any]) -> str:
            name = str(args.get("attendee_name") or "").strip()
            sched = str(args.get("scheduled_time") or "").strip()
            title = str(args.get("meeting_title") or "Consultation & Demo").strip()
            email = str(args.get("attendee_email") or "").strip() or None
            phone = str(args.get("attendee_phone") or self._phone or "").strip() or None
            notes = str(args.get("notes") or f"Requested slot: {sched}").strip()

            if not name or not sched:
                raise ValueError("Attendee name and exact appointment time are required")
            timezone = await self._call_repo.get_timezone(self._org_id, self._lead_id)
            start_at, end_at = parse_appointment_datetime(sched, timezone)
            existing, _, _ = await self._call_repo.list_appointments(
                self._org_id,
                call_session_id=self._call_session.id,
                status_filter="confirmed",
                deduplicate=False,
                page=1,
                page_size=1,
            )
            if existing:
                appt = existing[0]
                appt.attendee_name = name[:160]
                if email:
                    appt.attendee_email = email
                if phone:
                    appt.attendee_phone = phone
                appt.timezone = timezone
                appt.scheduled_start = start_at
                appt.scheduled_end = end_at
                appt.meeting_title = title[:255]
                appt.notes = notes
            else:
                appt = CallAppointment(
                    call_session_id=self._call_session.id,
                    organization_id=self._org_id,
                    lead_id=self._lead_id,
                    attendee_name=name[:160],
                    attendee_email=email,
                    attendee_phone=phone,
                    scheduled_start=start_at,
                    scheduled_end=end_at,
                    timezone=timezone,
                    meeting_title=title[:255],
                    calendar_provider="workspace_crm",
                    status="confirmed",
                    notes=notes,
                )
                self._session.add(appt)
            await self._session.flush()
            return json.dumps(
                {
                    "appointment_id": str(appt.id),
                    "status": "saved_in_crm",
                    "attendee_name": name,
                    "scheduled_time": sched,
                    "note": "To send an actual calendar invite or email confirmation, also execute "
                    "a connected Google Calendar or Gmail tool if available.",
                }
            )

        self._register(
            name="book_calendar_appointment",
            description="Record a requested meeting/appointment in the workspace CRM.",
            parameters={
                "type": "object",
                "properties": {
                    "attendee_name": {"type": "string"},
                    "scheduled_time": {"type": "string"},
                    "meeting_title": {"type": "string"},
                    "attendee_email": {"type": "string"},
                    "attendee_phone": {"type": "string"},
                    "notes": {"type": "string"},
                },
                "required": ["attendee_name", "scheduled_time"],
            },
            provider_type="internal:calendar",
            runner=_book_appt,
        )

    async def _connect_mcp_session(
        self, *, endpoint_url: str, headers: dict[str, str], transport: str, timeout_sec: float
    ) -> ClientSession:
        if transport == "streamable_http":
            http_client = await self._stack.enter_async_context(
                httpx.AsyncClient(headers=headers, timeout=httpx.Timeout(timeout_sec))
            )
            streams = await self._stack.enter_async_context(
                streamable_http_client(endpoint_url, http_client=http_client)
            )
        else:
            streams = await self._stack.enter_async_context(
                sse_client(url=endpoint_url, headers=headers or None, timeout=timeout_sec)
            )
        mcp_session = await self._stack.enter_async_context(ClientSession(streams[0], streams[1]))
        await mcp_session.initialize()
        return mcp_session

    async def _bind_composio_sdk(
        self, provider: ProviderConfiguration, allowed_names: set[str]
    ) -> None:
        creds = self._cipher.decrypt_dict(provider.encrypted_credentials)
        api_key = str(creds.get("api_key") or "").strip()
        if not api_key:
            raise ValueError("Composio credentials are missing an API key")
        try:
            from importlib import import_module

            composio = await asyncio.to_thread(import_module, "composio")

            toolset = await asyncio.to_thread(
                composio.ComposioToolSet,
                api_key=api_key,
                entity_id=str(self._org_id),
            )
            accounts = await asyncio.to_thread(toolset.get_connected_accounts)
            active_apps = sorted(
                {
                    str(getattr(acc, "appName", "")).lower()
                    for acc in accounts
                    if str(getattr(acc, "status", "")).upper() == "ACTIVE"
                    and getattr(acc, "appName", None)
                }
            )
            if not active_apps:
                return

            actions = await asyncio.to_thread(toolset.get_action_schemas, apps=active_apps)
            org_str = str(self._org_id)
            for action_model in actions:
                action_name = getattr(action_model, "name", None)
                if not action_name or (
                    "*" not in allowed_names and action_name not in allowed_names
                ):
                    continue
                desc = (
                    getattr(action_model, "description", None)
                    or f"Execute {action_name} via Composio"
                )
                params = getattr(action_model, "parameters", None) or {}

                async def _run_sdk(
                    args: dict[str, Any], _act: str = str(action_name), _ts: Any = toolset
                ) -> str:
                    res = await asyncio.to_thread(
                        _ts.execute_action,
                        action=_act,
                        params=args,
                        entity_id=org_str,
                    )
                    return json.dumps(res, ensure_ascii=False)

                self._register(
                    name=str(action_name),
                    description=str(desc),
                    parameters=dict(params) if isinstance(params, dict) else {},
                    provider_type="composio:sdk",
                    runner=_run_sdk,
                    provider_id=provider.id,
                )
        except Exception as exc:
            raise ValueError(f"Unable to connect to Composio provider '{provider.name}'") from exc

    async def _bind_scoped_mcp_tools(self) -> None:
        perms = await self._tool_repo.list_agent_permissions(self._org_id, self._agent_id)
        active_perms = [
            p
            for p in perms
            if p.is_enabled and p.approval_policy != "disabled" and p.provider_config_id
        ]
        if not active_perms:
            return

        by_provider: dict[uuid.UUID, set[str]] = {}
        for p in active_perms:
            assert p.provider_config_id is not None
            by_provider.setdefault(p.provider_config_id, set()).add(p.tool_name)

        for provider_id, allowed_names in by_provider.items():
            provider = await self._provider_repo.get_provider(self._org_id, provider_id)
            if not provider or not provider.is_active:
                continue
            try:
                creds = self._cipher.decrypt_dict(provider.encrypted_credentials)
                if provider.category == "composio" and not is_composio_consumer_key(
                    str(creds.get("api_key") or "")
                ):
                    await self._bind_composio_sdk(provider, allowed_names)
                    continue
                spec = resolve_mcp_connection_details(
                    creds,
                    provider.config_json or {},
                    category=provider.category,
                    provider_name=provider.name,
                )
                timeout_sec = float((provider.config_json or {}).get("timeout_seconds", 10.0))
                mcp_sess = await asyncio.wait_for(
                    self._connect_mcp_session(
                        endpoint_url=spec.endpoint_url,
                        headers=spec.headers,
                        transport=spec.transport,
                        timeout_sec=timeout_sec,
                    ),
                    timeout=timeout_sec + 2.0,
                )
                listed = await mcp_sess.list_tools()
                for t in getattr(listed, "tools", []):
                    t_name = str(t.name)
                    if "*" not in allowed_names and t_name not in allowed_names:
                        continue
                    schema = dict(
                        getattr(t, "inputSchema", None) or getattr(t, "input_schema", None) or {}
                    )

                    async def _run_mcp(
                        args: dict[str, Any], _sess: ClientSession = mcp_sess, _name: str = t_name
                    ) -> str:
                        res = await _sess.call_tool(_name, arguments=args)
                        return _extract_mcp_text(res)

                    self._register(
                        name=t_name,
                        description=str(t.description or f"Execute {t_name} via {provider.name}"),
                        parameters=schema,
                        provider_type=f"mcp:{provider.provider_key}",
                        runner=_run_mcp,
                        provider_id=provider.id,
                    )
            except Exception as exc:
                raise ValueError(f"Unable to connect to tool provider '{provider.name}'") from exc

    async def confirm_latest_action(self, text: str) -> None:
        if not re.fullmatch(
            r"(?:yes(?: please)?|confirm|confirmed|please proceed|go ahead|haan|ha)[.! ]*",
            text.strip(),
            re.IGNORECASE,
        ):
            return
        async with self._execution_lock:
            pending = list(
                (
                    await self._session.scalars(
                        select(ToolExecution)
                        .where(
                            ToolExecution.organization_id == self._org_id,
                            ToolExecution.call_session_id == self._call_session.id,
                            ToolExecution.status == "approval_pending",
                            ToolExecution.executed_at > datetime.now(UTC) - timedelta(minutes=5),
                        )
                        .with_for_update()
                    )
                ).all()
            )
            pending = [
                item
                for item in pending
                if item.result_json.get("approval_policy") == "confirm_verbal"
            ]
            if len(pending) == 1:
                pending[0].status = "approved"
                pending[0].result_json = {**pending[0].result_json, "caller_confirmation": text}
            await self._session.commit()

    async def execute(
        self, tool_name: str, args: dict[str, Any], *, approval_id: uuid.UUID | None = None
    ) -> tuple[str, ExecutedToolRecord]:
        async with self._execution_lock:
            return await self._execute(tool_name, args, approval_id=approval_id)

    async def _execute(
        self, tool_name: str, args: dict[str, Any], *, approval_id: uuid.UUID | None = None
    ) -> tuple[str, ExecutedToolRecord]:
        started = time.perf_counter()
        provider_type, runner = self._runners.get(tool_name, ("unknown", None))
        provider_id = self._provider_ids.get(tool_name)
        status = "blocked"
        result: dict[str, Any] = {}
        row = None
        try:
            call = await self._session.scalar(
                select(CallSession)
                .where(
                    CallSession.id == self._call_session.id,
                    CallSession.organization_id == self._org_id,
                )
                .execution_options(populate_existing=True)
                .with_for_update()
            )
            if call is None or call.termination_reason in {"data_erased", "data_expired"}:
                raise ValueError("This conversation is unavailable")
            if runner is None:
                raise ValueError("Tool is unavailable or not permitted")
            permission = await self._session.scalar(
                select(AgentToolPermission)
                .where(
                    AgentToolPermission.organization_id == self._org_id,
                    AgentToolPermission.agent_id == self._agent_id,
                    AgentToolPermission.provider_config_id == provider_id,
                    AgentToolPermission.tool_name.in_([tool_name, "*"]),
                )
                .order_by((AgentToolPermission.tool_name == tool_name).desc())
                .execution_options(populate_existing=True)
            )
            if provider_id:
                provider = await self._session.scalar(
                    select(ProviderConfiguration)
                    .where(
                        ProviderConfiguration.organization_id == self._org_id,
                        ProviderConfiguration.id == provider_id,
                    )
                    .execution_options(populate_existing=True)
                )
                if not provider or not provider.is_active or not permission:
                    raise ValueError("Provider or tool permission is unavailable")
            if permission and (
                not permission.is_enabled or permission.approval_policy == "disabled"
            ):
                raise ValueError("This tool is disabled")
            jsonschema.validate(args, self._schemas[tool_name])
            if permission and permission.allowed_args_schema_json:
                jsonschema.validate(args, permission.allowed_args_schema_json)
            policy = permission.approval_policy if permission else "auto"
            timeout = permission.timeout_ms / 1000 if permission else 30
            fingerprint = json.dumps(args, sort_keys=True, separators=(",", ":"), default=str)
            digest = hashlib.sha256(
                f"{self._call_session.id}:{provider_id}:{tool_name}:{fingerprint}".encode()
            ).hexdigest()
            idem_key = f"tool-{digest}"
            if tool_name.startswith("search_"):
                idem_key = f"read-{uuid.uuid4().hex}"
            existing = await self._session.scalar(
                select(ToolExecution).where(
                    ToolExecution.organization_id == self._org_id,
                    ToolExecution.idempotency_key == idem_key,
                )
            )
            if (
                existing
                and existing.executed_at
                < datetime.now(UTC) - timedelta(minutes=self._settings.tool_approval_minutes)
                and existing.status in {"approved", "approval_pending"}
            ):
                existing.status = "expired"
                await self._session.commit()
            if existing and existing.status == "approved" and approval_id is None:
                approval_id = existing.id
            if approval_id:
                if not existing or existing.id != approval_id or existing.arguments_json != args:
                    raise ValueError("Approval does not match this action")
                claimed = await self._session.scalar(
                    update(ToolExecution)
                    .where(
                        ToolExecution.id == approval_id,
                        ToolExecution.status == "approved",
                    )
                    .values(status="running")
                    .returning(ToolExecution.id)
                )
                if not claimed:
                    raise ValueError("This action is not approved or has already started")
                row = existing
                await self._session.commit()
            elif existing:
                return json.dumps(
                    {
                        "status": existing.status,
                        "execution_id": str(existing.id),
                        **existing.result_json,
                    }
                ), ExecutedToolRecord(
                    tool_name=tool_name,
                    provider_type=provider_type,
                    status=existing.status,
                    latency_ms=existing.latency_ms,
                )
            else:
                pending = policy in {"require_human", "confirm_verbal"}
                row_id = uuid.uuid4()
                inserted = await self._session.scalar(
                    insert(ToolExecution)
                    .values(
                        id=row_id,
                        call_session_id=self._call_session.id,
                        organization_id=self._org_id,
                        tool_name=tool_name,
                        provider_type=provider_type,
                        idempotency_key=idem_key,
                        arguments_json=args,
                        result_json={
                            "provider_id": str(provider_id) if provider_id else None,
                            "approval_policy": policy,
                        },
                        status="approval_pending" if pending else "running",
                        latency_ms=0,
                    )
                    .on_conflict_do_nothing(index_elements=[ToolExecution.idempotency_key])
                    .returning(ToolExecution.id)
                )
                await self._session.commit()
                if inserted is None:
                    raise ValueError("An identical action is already being handled")
                row = await self._session.get(ToolExecution, row_id)
                if pending:
                    return json.dumps(
                        {
                            "status": "approval_pending",
                            "execution_id": str(row.id),
                            "message": "This action has not executed. Approval is required.",
                        }
                    ), ExecutedToolRecord(
                        tool_name=tool_name,
                        provider_type=provider_type,
                        status="approval_pending",
                        latency_ms=0,
                    )
            raw_result = await asyncio.wait_for(runner(args), timeout=timeout)
            result_text = sanitize_untrusted_text(raw_result, self._guardrail_cfg)
            try:
                parsed = json.loads(result_text)
                result = parsed if isinstance(parsed, dict) else {"result": parsed}
            except json.JSONDecodeError:
                result = {"text": result_text}
            status = (
                "failed"
                if result.get("error")
                or result.get("successful") is False
                or result.get("ok") is False
                else "success"
            )
        except TimeoutError:
            status = "unknown"
            result = {
                "error": "The action timed out. Its remote outcome must be checked before retrying."
            }
        except Exception as exc:
            status = "failed" if row else "blocked"
            result = {"error": str(exc)}
        latency_ms = int((time.perf_counter() - started) * 1000)
        if row:
            call = await self._session.scalar(
                select(CallSession)
                .where(
                    CallSession.id == self._call_session.id,
                    CallSession.organization_id == self._org_id,
                )
                .execution_options(populate_existing=True)
                .with_for_update()
            )
            if call.termination_reason in {"data_erased", "data_expired"}:
                row.arguments_json = {}
                status, result = "redacted", {"redacted": True}
            row.status = status
            row.result_json = result
            row.latency_ms = latency_ms
            await self._session.commit()
        return json.dumps({"status": status, **result}, ensure_ascii=False), ExecutedToolRecord(
            tool_name=tool_name,
            provider_type=provider_type,
            status=status,
            latency_ms=latency_ms,
        )
