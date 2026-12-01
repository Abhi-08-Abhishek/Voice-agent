from __future__ import annotations

import asyncio
import uuid
from typing import Any

import httpx2
from mcp import ClientSession
from mcp.client.sse import sse_client
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy.ext.asyncio import AsyncSession

from agent_core.mcp_helpers import resolve_mcp_connection_details
from app.core.config import Settings
from app.core.exceptions import AppError, NotFoundError, ValidationDomainError
from app.core.security import SecretCipher
from app.db.models.agent import AgentToolPermission
from app.repositories.agent_repo import AgentRepository
from app.repositories.provider_repo import ProviderRepository
from app.repositories.tool_repo import ToolPermissionRepository
from app.schemas.tool import (
    AgentToolPermissionItem,
    AgentToolPermissionOut,
    McpDiscoveredToolOut,
    McpDiscoveryResponse,
)


def _resolve_mcp_connection_details(
    creds: dict[str, Any], config_json: dict[str, Any], category: str = "mcp"
) -> tuple[str, dict[str, str], str]:
    try:
        spec = resolve_mcp_connection_details(creds, config_json, category=category)
    except ValueError as exc:
        raise ValidationDomainError(str(exc)) from exc
    return spec.endpoint_url, spec.headers, spec.transport


class McpIntegrationService:
    """Discovers live MCP tools and manages scoped per-agent tool policies."""

    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self._session = session
        self._settings = settings
        self._provider_repo = ProviderRepository(session)
        self._agent_repo = AgentRepository(session)
        self._tool_repo = ToolPermissionRepository(session)
        self._cipher = SecretCipher(settings.encryption_key)

    async def discover_tools(
        self, organization_id: uuid.UUID, provider_id: uuid.UUID
    ) -> McpDiscoveryResponse:
        provider = await self._provider_repo.get_provider(organization_id, provider_id)
        if not provider or not provider.is_active:
            raise NotFoundError("Active MCP provider configuration not found")
        if provider.category not in {"mcp", "crm", "composio"}:
            raise ValidationDomainError(
                f"Provider '{provider.name}' is category '{provider.category}', expected 'mcp' "
                f"or 'composio'"
            )

        creds = self._cipher.decrypt_dict(provider.encrypted_credentials)
        token = str(creds.get("api_key") or "")
        from agent_core.mcp_helpers import is_composio_consumer_key

        if provider.category == "composio" and not is_composio_consumer_key(token):
            from importlib import import_module

            module = await asyncio.to_thread(import_module, "composio")
            toolset = await asyncio.to_thread(
                module.ComposioToolSet, api_key=token, entity_id=str(organization_id)
            )
            accounts = await asyncio.to_thread(toolset.get_connected_accounts)
            apps = sorted(
                {
                    account.appName.lower()
                    for account in accounts
                    if str(account.status).upper() == "ACTIVE"
                }
            )
            actions = await asyncio.to_thread(toolset.get_action_schemas, apps=apps) if apps else []
            tools = [
                McpDiscoveredToolOut(
                    name=action.name,
                    description=action.description,
                    input_schema=action.parameters
                    if isinstance(action.parameters, dict)
                    else action.parameters.model_dump(),
                )
                for action in actions
            ]
            transport = "sdk"
        else:
            endpoint_url, headers, transport = _resolve_mcp_connection_details(
                creds, provider.config_json or {}, category=provider.category
            )
            timeout_sec = float((provider.config_json or {}).get("timeout_seconds", 8.0))
            try:
                tools = await asyncio.wait_for(
                    self._fetch_remote_tools(
                        endpoint_url=endpoint_url,
                        headers=headers,
                        transport=transport,
                        timeout_sec=timeout_sec,
                    ),
                    timeout=timeout_sec + 2,
                )
            except Exception as exc:
                raise AppError(
                    f"Unable to connect to MCP provider '{provider.name}'",
                    error_code="mcp_connection_error",
                    status_code=502,
                ) from exc

        return McpDiscoveryResponse(
            provider_id=provider.id,
            provider_name=provider.name,
            provider_key=provider.provider_key,
            transport=transport,
            tools=tools,
        )

    async def _fetch_remote_tools(
        self,
        *,
        endpoint_url: str,
        headers: dict[str, str],
        transport: str,
        timeout_sec: float,
    ) -> list[McpDiscoveredToolOut]:
        if transport == "streamable_http":
            async with (
                httpx2.AsyncClient(
                    headers=headers, timeout=httpx2.Timeout(timeout_sec)
                ) as http_client,
                streamable_http_client(endpoint_url, http_client=http_client) as streams,
                ClientSession(streams[0], streams[1]) as mcp_session,
            ):
                await mcp_session.initialize()
                result = await mcp_session.list_tools()
                return [
                    McpDiscoveredToolOut(
                        name=t.name,
                        description=t.description,
                        input_schema=dict(
                            getattr(t, "inputSchema", None)
                            or getattr(t, "input_schema", None)
                            or {}
                        ),
                    )
                    for t in result.tools
                ]

        async with (
            sse_client(url=endpoint_url, headers=headers or None, timeout=timeout_sec) as streams,
            ClientSession(streams[0], streams[1]) as mcp_session,
        ):
            await mcp_session.initialize()
            result = await mcp_session.list_tools()
            return [
                McpDiscoveredToolOut(
                    name=t.name,
                    description=t.description,
                    input_schema=dict(
                        getattr(t, "inputSchema", None) or getattr(t, "input_schema", None) or {}
                    ),
                )
                for t in result.tools
            ]

    async def list_agent_permissions(
        self, organization_id: uuid.UUID, agent_id: uuid.UUID
    ) -> list[AgentToolPermissionOut]:
        agent = await self._agent_repo.get_agent(
            organization_id, agent_id, with_active_version=False
        )
        if not agent:
            raise NotFoundError("Voice agent not found")
        items = await self._tool_repo.list_agent_permissions(organization_id, agent_id)
        return [AgentToolPermissionOut.model_validate(item) for item in items]

    async def replace_agent_permissions(
        self,
        organization_id: uuid.UUID,
        agent_id: uuid.UUID,
        items: list[AgentToolPermissionItem],
    ) -> list[AgentToolPermissionOut]:
        agent = await self._agent_repo.get_agent(
            organization_id, agent_id, with_active_version=False
        )
        if not agent:
            raise NotFoundError("Voice agent not found")

        seen: set[tuple[uuid.UUID | None, str]] = set()
        models: list[AgentToolPermission] = []
        for item in items:
            if item.provider_config_id is None:
                raise ValidationDomainError("Tool permissions require an external provider")
            from jsonschema import Draft202012Validator
            from jsonschema.exceptions import SchemaError

            try:
                Draft202012Validator.check_schema(item.allowed_args_schema_json)
            except SchemaError as exc:
                raise ValidationDomainError(
                    "Tool argument rules must be a valid JSON schema"
                ) from exc
            key = (item.provider_config_id, item.tool_name.strip())
            if key in seen:
                continue
            seen.add(key)

            if item.provider_config_id is not None:
                provider = await self._provider_repo.get_provider(
                    organization_id, item.provider_config_id
                )
                if (
                    not provider
                    or not provider.is_active
                    or provider.category not in {"mcp", "composio"}
                ):
                    raise ValidationDomainError(
                        f"Provider {item.provider_config_id} not found for this organization"
                    )

            models.append(
                AgentToolPermission(
                    agent_id=agent_id,
                    organization_id=organization_id,
                    provider_config_id=item.provider_config_id,
                    tool_name=item.tool_name.strip(),
                    approval_policy=item.approval_policy,
                    allowed_args_schema_json=dict(item.allowed_args_schema_json or {}),
                    timeout_ms=item.timeout_ms,
                    is_enabled=item.is_enabled,
                )
            )

        await self._tool_repo.replace_agent_permissions(organization_id, agent_id, models)
        await self._session.commit()
        return await self.list_agent_permissions(organization_id, agent_id)
