from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx

from agent_core.constants import COMPOSIO_MCP_URL, COMPOSIO_V3_BASE


@dataclass(slots=True, frozen=True)
class McpConnectionSpec:
    endpoint_url: str
    headers: dict[str, str]
    transport: str
    is_composio: bool = False


def is_composio_consumer_key(token: str) -> bool:
    return token.strip().startswith("ck_")


def resolve_mcp_connection_details(
    creds: dict[str, Any],
    config_json: dict[str, Any] | None = None,
    *,
    category: str = "mcp",
    provider_name: str = "",
) -> McpConnectionSpec:
    """Resolve endpoint URL, auth headers, and transport ('streamable_http' | 'sse')."""
    cfg = config_json or {}
    token = str(creds.get("api_key") or creds.get("bearer_token") or creds.get("key") or "").strip()
    endpoint_url = str(creds.get("endpoint_url") or cfg.get("endpoint_url") or "").strip()

    headers: dict[str, str] = {}
    if isinstance(creds.get("headers"), dict):
        for k, v in creds["headers"].items():
            headers[str(k)] = str(v)

    cat = category.strip().lower()
    is_composio = (
        cat == "composio"
        or is_composio_consumer_key(token)
        or (not endpoint_url and "composio" in provider_name.lower())
    )
    if is_composio:
        headers["x-consumer-api-key"] = token
        if "accept" not in {k.lower() for k in headers}:
            headers["Accept"] = "application/json, text/event-stream"
        return McpConnectionSpec(
            endpoint_url=COMPOSIO_MCP_URL,
            headers=headers,
            transport="streamable_http",
            is_composio=True,
        )

    if not endpoint_url:
        raise ValueError("MCP provider configuration is missing 'endpoint_url' credential/config")

    parsed = urlparse(endpoint_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("MCP endpoint_url must be a valid http(s) URL")

    if token and "authorization" not in {k.lower() for k in headers}:
        headers["Authorization"] = f"Bearer {token}"
    if "accept" not in {k.lower() for k in headers}:
        headers["Accept"] = "application/json, text/event-stream"

    configured_transport = str(cfg.get("transport") or "auto").lower()
    if configured_transport in {"streamable_http", "sse"}:
        transport = configured_transport
    elif parsed.path.lower().rstrip("/").endswith("/mcp"):
        transport = "streamable_http"
    else:
        transport = "sse"

    return McpConnectionSpec(
        endpoint_url=endpoint_url,
        headers=headers,
        transport=transport,
        is_composio=False,
    )


async def validate_composio_api_key(
    api_key: str, *, timeout_sec: float = 12.0, raise_on_network_error: bool = True
) -> str | None:
    """Validate a Composio key (`ck_` Connect MCP or `ak_`/`oak_` v3); returns error or None."""
    cleaned = api_key.strip()
    if not cleaned:
        return "Composio API key cannot be empty"

    async with httpx.AsyncClient(timeout=timeout_sec) as client:
        try:
            if is_composio_consumer_key(cleaned):
                resp = await client.post(
                    COMPOSIO_MCP_URL,
                    headers={
                        "x-consumer-api-key": cleaned,
                        "Content-Type": "application/json",
                    },
                    json={
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "initialize",
                        "params": {
                            "protocolVersion": "2024-11-05",
                            "capabilities": {},
                            "clientInfo": {"name": "voice-agent", "version": "1.0"},
                        },
                    },
                )
                if resp.status_code >= 400:
                    return f"Composio authentication returned HTTP {resp.status_code}"
                if resp.status_code == 401:
                    err_txt = resp.text
                    if "no matching Composio account" in err_txt or "rejected" in err_txt:
                        return (
                            f"Composio Connect MCP rejected Consumer key "
                            f"({cleaned[:5]}...{cleaned[-4:]}). "
                            "Check https://dashboard.composio.dev/~/connect/settings/sessions"
                        )
            else:
                resp = await client.get(
                    f"{COMPOSIO_V3_BASE}/auth_configs",
                    headers={"x-api-key": cleaned},
                    params={"limit": 1},
                )
                if resp.status_code == 401:
                    err = resp.json().get("error", {})
                    msg = err.get("message") or "Invalid API key"
                    fix = err.get("suggested_fix") or "Check https://app.composio.dev/settings"
                    return f"Invalid Composio API key: {msg}. {fix}"
                if resp.status_code >= 400:
                    return (
                        f"Composio API verification returned HTTP {resp.status_code}: "
                        f"{resp.text[:200]}"
                    )
        except httpx.RequestError as exc:
            if raise_on_network_error:
                return f"Network error verifying Composio API key: {exc}"
    return None


def extract_mcp_result_text(result: Any) -> dict[str, Any]:
    """Normalize MCP tool response payload into {'text': str, 'is_error': bool}."""
    parts: list[str] = []
    for item in getattr(result, "content", []) or []:
        text_val = getattr(item, "text", None)
        if text_val is not None:
            parts.append(str(text_val))
        else:
            parts.append(json.dumps(item.model_dump(by_alias=True), ensure_ascii=False))
    is_error = bool(getattr(result, "isError", False) or getattr(result, "is_error", False))
    return {"text": "\n".join(parts).strip() or "Completed", "is_error": is_error}
