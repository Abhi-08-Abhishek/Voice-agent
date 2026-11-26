from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import time
import uuid
from contextlib import AsyncExitStack
from dataclasses import dataclass
from typing import Any

import httpx2
import jsonschema
import redis.asyncio as aioredis
import structlog
from livekit.agents import ToolError, function_tool
from livekit.agents.llm.tool_context import FunctionTool, RawFunctionTool
from mcp import ClientSession
from mcp.client.sse import sse_client
from mcp.client.streamable_http import streamable_http_client

from app.loader import ToolPermissionProfile
from app.persistence import SessionPersistence

logger = structlog.get_logger(__name__)


@dataclass
class _ConnectedMcpServer:
    provider_id: uuid.UUID
    provider_name: str
    provider_key: str
    session: ClientSession
    tools_by_name: dict[str, Any]


def _extract_mcp_result_text(result: Any) -> dict[str, Any]:
    parts: list[str] = []
    for item in getattr(result, "content", []) or []:
        text_val = getattr(item, "text", None)
        if text_val is not None:
            parts.append(str(text_val))
        else:
            parts.append(json.dumps(item.model_dump(by_alias=True), ensure_ascii=False))
    return {"text": "\n".join(parts).strip() or "Completed", "is_error": bool(result.is_error)}


class AuditedMCPToolBridge:
    """Manages per-agent scoped MCP connections, policy enforcement, idempotency, and audit logs."""

    def __init__(
        self,
        *,
        organization_id: uuid.UUID,
        call_session_id: uuid.UUID,
        permissions: list[ToolPermissionProfile],
        persistence: SessionPersistence,
        redis_url: str = "",
    ) -> None:
        self._organization_id = organization_id
        self._call_session_id = call_session_id
        self._permissions = permissions
        self._persistence = persistence
        self._redis_url = redis_url
        self._redis: aioredis.Redis | None = None
        self._stack = AsyncExitStack()
        self._servers: dict[uuid.UUID, _ConnectedMcpServer] = {}
        self._tools: list[FunctionTool[Any, Any] | RawFunctionTool[Any, Any]] = []

    async def _get_redis(self) -> aioredis.Redis | None:
        if not self._redis_url:
            return None
        if self._redis is not None:
            return self._redis
        try:
            client = aioredis.from_url(self._redis_url, decode_responses=True)
            await client.ping()
            self._redis = client
            return client
        except Exception:
            return None

    async def setup(self) -> list[FunctionTool[Any, Any] | RawFunctionTool[Any, Any]]:
        """Connect to permitted MCP servers and wrap only explicitly allowed tools."""
        if not self._permissions:
            return []

        unique_providers: dict[uuid.UUID, ToolPermissionProfile] = {}
        for perm in self._permissions:
            if perm.provider_config_id and perm.endpoint_url:
                unique_providers.setdefault(perm.provider_config_id, perm)

        for provider_id, cfg in unique_providers.items():
            try:
                server = await self._connect_provider(provider_id, cfg)
                self._servers[provider_id] = server
            except Exception as exc:
                logger.warning(
                    "mcp.provider_connect_failed",
                    provider_id=str(provider_id),
                    provider_name=cfg.provider_name,
                    error=str(exc),
                )

        built_tools: list[FunctionTool[Any, Any] | RawFunctionTool[Any, Any]] = []
        for perm in self._permissions:
            if not perm.provider_config_id or perm.provider_config_id not in self._servers:
                continue
            server = self._servers[perm.provider_config_id]
            if perm.tool_name == "*":
                for r_tool in server.tools_by_name.values():
                    built_tools.append(self._wrap_tool(server, r_tool, perm))
                continue
            remote_tool = server.tools_by_name.get(perm.tool_name)
            if remote_tool is None:
                logger.warning(
                    "mcp.permitted_tool_missing",
                    tool_name=perm.tool_name,
                    provider_name=perm.provider_name,
                )
                continue
            built_tools.append(self._wrap_tool(server, remote_tool, perm))

        self._tools = built_tools
        return built_tools

    async def _connect_provider(
        self, provider_id: uuid.UUID, cfg: ToolPermissionProfile
    ) -> _ConnectedMcpServer:
        timeout_sec = max(2.0, cfg.timeout_ms / 1000.0)
        headers = dict(cfg.headers or {})
        if "accept" not in {k.lower() for k in headers}:
            headers["Accept"] = "application/json, text/event-stream"

        if cfg.transport == "streamable_http":
            http_client = await self._stack.enter_async_context(
                httpx2.AsyncClient(headers=headers, timeout=httpx2.Timeout(timeout_sec))
            )
            streams = await self._stack.enter_async_context(
                streamable_http_client(cfg.endpoint_url, http_client=http_client)
            )
        else:
            streams = await self._stack.enter_async_context(
                sse_client(
                    url=cfg.endpoint_url,
                    headers=headers or None,
                    timeout=timeout_sec,
                )
            )

        session = await self._stack.enter_async_context(ClientSession(streams[0], streams[1]))
        await session.initialize()
        listed = await session.list_tools()
        tools_by_name = {tool.name: tool for tool in listed.tools}
        return _ConnectedMcpServer(
            provider_id=provider_id,
            provider_name=cfg.provider_name,
            provider_key=cfg.provider_key,
            session=session,
            tools_by_name=tools_by_name,
        )

    def _compute_idempotency_key(
        self, provider_id: uuid.UUID, tool_name: str, args: dict[str, Any]
    ) -> str:
        payload = json.dumps(args, sort_keys=True, separators=(",", ":"), default=str)
        digest = hashlib.sha256(
            f"{self._call_session_id}:{provider_id}:{tool_name}:{payload}".encode()
        ).hexdigest()
        return f"call_{self._call_session_id.hex[:12]}_{tool_name[:40]}_{digest[:32]}"

    def _wrap_tool(
        self,
        server: _ConnectedMcpServer,
        remote_tool: Any,
        perm: ToolPermissionProfile,
    ) -> FunctionTool[Any, Any] | RawFunctionTool[Any, Any]:
        base_schema = copy.deepcopy(getattr(remote_tool, "input_schema", None) or {})
        if not isinstance(base_schema, dict) or not base_schema.get("type"):
            base_schema = {"type": "object", "properties": {}}
        base_schema.setdefault("properties", {})

        exposed_schema = copy.deepcopy(base_schema)
        remote_had_confirmed_prop = "caller_confirmed" in exposed_schema["properties"]
        description = getattr(remote_tool, "description", None) or f"MCP tool {perm.tool_name}"

        if perm.approval_policy == "confirm_verbal":
            if not remote_had_confirmed_prop:
                exposed_schema["properties"]["caller_confirmed"] = {
                    "type": "boolean",
                    "description": (
                        "Must be true ONLY after the caller has verbally confirmed this action."
                    ),
                }
                req = list(exposed_schema.get("required") or [])
                if "caller_confirmed" not in req:
                    req.append("caller_confirmed")
                exposed_schema["required"] = req
            description = (
                f"{description} "
                "[POLICY: Obtain explicit verbal confirmation from the caller first.]"
            )
        elif perm.approval_policy == "require_human":
            description = (
                f"{description} [POLICY: Queues request for human specialist approval rather "
                "than running automatically.]"
            )

        async def _invoke(raw_arguments: dict[str, Any]) -> str:
            started = time.perf_counter()
            args_copy = dict(raw_arguments or {})
            caller_confirmed = bool(args_copy.get("caller_confirmed", False))
            forwarded_args = dict(args_copy)
            if not remote_had_confirmed_prop:
                forwarded_args.pop("caller_confirmed", None)

            if perm.approval_policy == "confirm_verbal" and not caller_confirmed:
                await self._persistence.record_tool_execution(
                    tool_name=perm.tool_name,
                    provider_type=f"mcp:{server.provider_key}",
                    idempotency_key=f"confirm_prompt_{uuid.uuid4().hex}",
                    arguments_json=forwarded_args,
                    result_json={"reason": "verbal_confirmation_required"},
                    status="approval_pending",
                    latency_ms=int((time.perf_counter() - started) * 1000),
                )
                return (
                    "Caller verbal confirmation is required before running this action. "
                    "Please confirm with the caller aloud, then retry with caller_confirmed=true."
                )

            idem_key = self._compute_idempotency_key(
                server.provider_id, perm.tool_name, forwarded_args
            )

            if perm.approval_policy == "require_human":
                existing = await self._persistence.get_existing_tool_execution(idem_key)
                if not existing:
                    await self._persistence.record_tool_execution(
                        tool_name=perm.tool_name,
                        provider_type=f"mcp:{server.provider_key}",
                        idempotency_key=idem_key,
                        arguments_json=forwarded_args,
                        result_json={"queued_for_human_approval": True},
                        status="approval_pending",
                        latency_ms=int((time.perf_counter() - started) * 1000),
                    )
                return (
                    f"Action '{perm.tool_name}' has been queued for human specialist approval. "
                    "Do not promise immediate completion; let the caller know our team handles it."
                )

            # Validate arguments against remote JSON schema + tenant policy schema
            try:
                jsonschema.validate(instance=forwarded_args, schema=base_schema)
                if perm.allowed_args_schema:
                    jsonschema.validate(instance=forwarded_args, schema=perm.allowed_args_schema)
            except jsonschema.ValidationError as exc:
                await self._persistence.record_tool_execution(
                    tool_name=perm.tool_name,
                    provider_type=f"mcp:{server.provider_key}",
                    idempotency_key=f"invalid_{uuid.uuid4().hex}",
                    arguments_json=forwarded_args,
                    result_json={"validation_error": exc.message},
                    status="failed",
                    latency_ms=int((time.perf_counter() - started) * 1000),
                )
                raise ToolError(f"Invalid arguments for '{perm.tool_name}': {exc.message}") from exc

            # Check Redis + DB idempotency before hitting external MCP
            redis_client = await self._get_redis()
            if redis_client:
                cached = await redis_client.get(f"mcp_idem:{idem_key}")
                if cached:
                    return str(json.loads(cached).get("text", cached))

            existing_db = await self._persistence.get_existing_tool_execution(idem_key)
            if existing_db is not None:
                return str(existing_db.get("text", json.dumps(existing_db)))

            try:
                mcp_res = await asyncio.wait_for(
                    server.session.call_tool(perm.tool_name, forwarded_args),
                    timeout=perm.timeout_ms / 1000.0,
                )
            except TimeoutError as exc:
                latency_ms = int((time.perf_counter() - started) * 1000)
                await self._persistence.record_tool_execution(
                    tool_name=perm.tool_name,
                    provider_type=f"mcp:{server.provider_key}",
                    idempotency_key=f"timeout_{uuid.uuid4().hex}",
                    arguments_json=forwarded_args,
                    result_json={"error": f"Timeout after {perm.timeout_ms}ms"},
                    status="timeout",
                    latency_ms=latency_ms,
                )
                raise ToolError(
                    f"Tool '{perm.tool_name}' timed out after {perm.timeout_ms}ms"
                ) from exc
            except Exception as exc:
                latency_ms = int((time.perf_counter() - started) * 1000)
                await self._persistence.record_tool_execution(
                    tool_name=perm.tool_name,
                    provider_type=f"mcp:{server.provider_key}",
                    idempotency_key=f"err_{uuid.uuid4().hex}",
                    arguments_json=forwarded_args,
                    result_json={"error": str(exc)},
                    status="failed",
                    latency_ms=latency_ms,
                )
                raise ToolError(f"Tool '{perm.tool_name}' failed: {exc}") from exc

            extracted = _extract_mcp_result_text(mcp_res)
            latency_ms = int((time.perf_counter() - started) * 1000)
            status = "failed" if extracted["is_error"] else "success"
            persisted_key = idem_key if status == "success" else f"err_{uuid.uuid4().hex}"

            await self._persistence.record_tool_execution(
                tool_name=perm.tool_name,
                provider_type=f"mcp:{server.provider_key}",
                idempotency_key=persisted_key,
                arguments_json=forwarded_args,
                result_json=extracted,
                status=status,
                latency_ms=latency_ms,
            )

            if extracted["is_error"]:
                raise ToolError(extracted["text"])

            if redis_client:
                await redis_client.set(
                    f"mcp_idem:{idem_key}", json.dumps(extracted), ex=3600
                )
            return str(extracted["text"])

        return function_tool(
            _invoke,
            raw_schema={
                "name": perm.tool_name,
                "description": description,
                "parameters": exposed_schema,
            },
        )

    async def close(self) -> None:
        try:
            await self._stack.aclose()
        except Exception as exc:
            logger.debug("mcp.close_warning", error=str(exc))
        if self._redis is not None:
            await self._redis.aclose()
            self._redis = None
