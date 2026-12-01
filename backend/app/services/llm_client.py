from __future__ import annotations

import json
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agent_core.constants import (
    OPENAI_COMPAT_CHAT_URLS,
)
from agent_core.constants import (
    normalize_chat_model as _normalize_chat_model,
)
from app.core.config import Settings
from app.core.exceptions import ValidationDomainError
from app.core.security import SecretCipher
from app.db.models.provider import ProviderConfiguration


def normalize_chat_model(provider_key: str, model: str) -> str:
    try:
        return _normalize_chat_model(provider_key, model)
    except ValueError as exc:
        raise ValidationDomainError(str(exc)) from exc


@dataclass(slots=True)
class ExecutedToolRecord:
    tool_name: str
    provider_type: str
    status: str
    latency_ms: int


@dataclass(slots=True)
class LlmTurnResult:
    content: str
    executed_tools: list[ExecutedToolRecord] = field(default_factory=list)


async def resolve_org_llm_credentials(
    session: AsyncSession,
    settings: Settings,
    *,
    organization_id: uuid.UUID,
    provider_id: uuid.UUID | None = None,
    provider_key: str | None = None,
) -> tuple[str, str, str]:
    """Resolve an active organization LLM key + default model, or raise ValidationDomainError."""
    cipher = SecretCipher(settings.encryption_key)
    provider: ProviderConfiguration | None = None

    if provider_id is not None:
        stmt = select(ProviderConfiguration).where(
            ProviderConfiguration.id == provider_id,
            ProviderConfiguration.organization_id == organization_id,
            ProviderConfiguration.is_active.is_(True),
        )
        provider = (await session.execute(stmt)).scalar_one_or_none()
        if provider is None or (provider_key and provider.provider_key != provider_key):
            raise ValidationDomainError(
                "The selected LLM provider is unavailable, inactive, or mismatched"
            )

    if provider is None and provider_key:
        stmt = (
            select(ProviderConfiguration)
            .where(
                ProviderConfiguration.organization_id == organization_id,
                ProviderConfiguration.category.in_(["llm", "realtime"]),
                ProviderConfiguration.provider_key == provider_key.lower(),
                ProviderConfiguration.is_active.is_(True),
            )
            .order_by(ProviderConfiguration.is_default.desc())
        )
        provider = (await session.execute(stmt)).scalars().first()

    if provider is None and not provider_key:
        stmt = (
            select(ProviderConfiguration)
            .where(
                ProviderConfiguration.organization_id == organization_id,
                ProviderConfiguration.category.in_(["llm", "realtime"]),
                ProviderConfiguration.is_active.is_(True),
            )
            .order_by(
                ProviderConfiguration.is_default.desc(),
                ProviderConfiguration.updated_at.desc(),
            )
        )
        provider = (await session.execute(stmt)).scalars().first()

    if provider is None:
        label = f"'{provider_key}' " if provider_key else ""
        raise ValidationDomainError(
            f"No active {label}LLM API key found. Add it in Settings -> Providers."
        )

    creds = cipher.decrypt_dict(provider.encrypted_credentials)
    api_key = str(creds.get("api_key") or "").strip()
    if not api_key:
        raise ValidationDomainError(
            f"Stored credentials for '{provider.name}' do not contain an api_key."
        )

    resolved_key = provider.provider_key.lower()
    cfg_model = str((provider.config_json or {}).get("model") or "").strip()
    default_model = str((provider.config_json or {}).get("chat_model") or cfg_model).strip()
    return resolved_key, api_key, default_model


def _parse_tool_args(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        parsed = json.loads(str(raw))
    except (TypeError, ValueError) as exc:
        raise ValidationDomainError("The model returned malformed tool arguments") from exc
    if not isinstance(parsed, dict):
        raise ValidationDomainError("Tool arguments must be a JSON object")
    return parsed


async def invoke_llm_with_tools(
    *,
    provider_key: str,
    api_key: str,
    model: str,
    temperature: float,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    tool_executor: Callable[[str, dict[str, Any]], Awaitable[tuple[str, ExecutedToolRecord]]]
    | None = None,
    max_tokens: int = 600,
    json_mode: bool = False,
    max_rounds: int = 5,
) -> LlmTurnResult:
    """Execute chat completion with multi-turn function calling against real registered tools."""
    url = OPENAI_COMPAT_CHAT_URLS.get(provider_key)
    if not url:
        raise ValidationDomainError(
            f"Chat completions are not configured for provider '{provider_key}'."
        )

    headers: dict[str, str] = {"Content-Type": "application/json"}
    if provider_key == "sarvam":
        headers["api-subscription-key"] = api_key
    else:
        headers["Authorization"] = f"Bearer {api_key}"

    working_messages: list[dict[str, Any]] = list(messages)
    executed_tools: list[ExecutedToolRecord] = []
    chat_model = normalize_chat_model(provider_key, model)

    async with httpx.AsyncClient(timeout=45.0) as client:
        for _round in range(max_rounds):
            payload: dict[str, Any] = {
                "model": chat_model,
                "temperature": temperature,
                "messages": working_messages,
                "max_tokens": max_tokens,
            }
            if tools and tool_executor is not None:
                payload["tools"] = tools
                payload["tool_choice"] = "auto"
            elif json_mode and provider_key in ("openai", "groq", "google"):
                payload["response_format"] = {"type": "json_object"}

            resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code != 200:
                raise ValidationDomainError(
                    f"LLM provider '{provider_key}' returned HTTP {resp.status_code}: "
                    f"{resp.text[:300]}"
                )

            data = resp.json()
            choices = data.get("choices") or []
            if not choices:
                raise ValidationDomainError("LLM provider returned an empty response")

            msg = choices[0].get("message") or {}
            tool_calls = msg.get("tool_calls") or []
            if tool_calls and tool_executor is not None:
                working_messages.append(
                    {
                        "role": "assistant",
                        "content": msg.get("content") or "",
                        "tool_calls": tool_calls,
                    }
                )
                for call in tool_calls:
                    fn = call.get("function") or {}
                    tool_name = str(fn.get("name") or "")
                    args = _parse_tool_args(fn.get("arguments"))
                    result_text, audit_rec = await tool_executor(tool_name, args)
                    executed_tools.append(audit_rec)
                    working_messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": str(call.get("id") or tool_name),
                            "content": result_text,
                        }
                    )
                continue

            content = str(msg.get("content") or "").strip()
            if not content:
                raise ValidationDomainError("LLM returned blank message content")
            return LlmTurnResult(content=content, executed_tools=executed_tools)

    raise ValidationDomainError("Exceeded maximum tool-calling iterations without a final response")


async def invoke_llm_chat(
    *,
    provider_key: str,
    api_key: str,
    model: str,
    temperature: float,
    messages: list[dict[str, str]],
    max_tokens: int = 500,
    json_mode: bool = False,
) -> str:
    """Single-turn convenience wrapper around invoke_llm_with_tools."""
    res = await invoke_llm_with_tools(
        provider_key=provider_key,
        api_key=api_key,
        model=model,
        temperature=temperature,
        messages=messages,
        max_tokens=max_tokens,
        json_mode=json_mode,
    )
    return res.content
