from __future__ import annotations

import json
import uuid
import httpx
import structlog
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import NotFoundError, ValidationDomainError
from app.core.security import SecretCipher
from app.db.models.provider import ProviderConfiguration

logger = structlog.get_logger(__name__)

COMPOSIO_V3_BASE = "https://backend.composio.dev/api/v3"


class ComposioService:
    """Tenant-scoped Composio integration service using live v3 APIs with zero hardcoding."""

    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self._session = session
        self._settings = settings
        self._cipher = SecretCipher(settings.encryption_key)

    def _decrypt_key(self, ciphertext: str) -> str:
        """Robustly decrypt API key from encrypted dictionary or string."""
        try:
            data = self._cipher.decrypt_dict(ciphertext)
            return str(data.get("api_key") or data.get("key") or "")
        except Exception:
            pass
        try:
            raw = self._cipher._fernet.decrypt(ciphertext.encode("ascii")).decode("utf-8")
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    return str(parsed.get("api_key") or parsed.get("key") or raw).strip()
            except Exception:
                pass
            return raw.strip()
        except Exception:
            return ""

    async def get_configuration(
        self, organization_id: uuid.UUID
    ) -> ProviderConfiguration | None:
        stmt = select(ProviderConfiguration).where(
            ProviderConfiguration.organization_id == organization_id,
            ProviderConfiguration.category == "composio",
            ProviderConfiguration.is_active.is_(True),
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def save_api_key(
        self,
        organization_id: uuid.UUID,
        api_key: str,
    ) -> dict[str, Any]:
        cleaned_key = api_key.strip()
        if not cleaned_key:
            raise ValidationDomainError("Composio API key cannot be empty")

        # Validate key against Composio API
        async with httpx.AsyncClient(timeout=15.0) as client:
            try:
                if cleaned_key.startswith("ck_"):
                    # Validate against Composio Connect MCP gateway
                    resp = await client.post(
                        "https://connect.composio.dev/mcp",
                        headers={"x-consumer-api-key": cleaned_key, "Content-Type": "application/json"},
                        json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05", "capabilities": {}, "clientInfo": {"name": "voice-agent", "version": "1.0"}}},
                    )
                    if resp.status_code == 401:
                        err_txt = resp.text
                        if "no matching Composio account" in err_txt or "rejected" in err_txt:
                            raise ValidationDomainError(
                                f"Composio Connect MCP rejected Consumer key ({cleaned_key[:5]}...{cleaned_key[-4:]}). "
                                "Please verify your key from https://dashboard.composio.dev/~/connect/settings/sessions"
                            )
                else:
                    # Validate against Composio v3 Developer API
                    resp = await client.get(
                        f"{COMPOSIO_V3_BASE}/auth_configs",
                        headers={"x-api-key": cleaned_key},
                        params={"limit": 1},
                    )
                    if resp.status_code == 401:
                        err_msg = resp.json().get("error", {}).get("message", "Invalid API key")
                        raise ValidationDomainError(
                            f"Invalid Composio API key: {err_msg}. Composio project keys start with 'ak_' or 'oak_'. Copy your key from https://app.composio.dev/settings"
                        )
                    if resp.status_code >= 400:
                        raise ValidationDomainError(
                            f"Composio API verification returned HTTP {resp.status_code}: {resp.text}"
                        )
            except httpx.RequestError as exc:
                logger.warning("composio.network_error", error=str(exc))
                raise ValidationDomainError(f"Network error verifying Composio API key: {exc}") from exc

        encrypted = self._cipher.encrypt_dict({"api_key": cleaned_key})
        now = datetime.now(UTC)

        existing = await self.get_configuration(organization_id)
        if not existing:
            config = ProviderConfiguration(
                id=uuid.uuid4(),
                organization_id=organization_id,
                name="Composio Managed Integrations",
                category="composio",
                provider_key="google_workspace",
                encrypted_credentials=encrypted,
                credentials_hint_json={"has_key": True, "masked_key": f"...{cleaned_key[-4:]}"},
                config_json={"entity_id": str(organization_id)},
                is_default=True,
                is_active=True,
                created_at=now,
                updated_at=now,
            )
            self._session.add(config)
        else:
            existing.encrypted_credentials = encrypted
            existing.credentials_hint_json = {"has_key": True, "masked_key": f"...{cleaned_key[-4:]}"}
            existing.is_active = True
            existing.updated_at = now

        await self._session.commit()
        return {
            "status": "success",
            "message": "Composio API key verified and stored securely",
            "masked_key": f"...{cleaned_key[-4:]}",
        }

    async def get_status(self, organization_id: uuid.UUID) -> dict[str, Any]:
        """Fetch real-time connected accounts directly from Composio v3 API."""
        cfg = await self.get_configuration(organization_id)
        if not cfg:
            return {
                "is_configured": False,
                "masked_key": None,
                "connected_accounts": [],
            }

        api_key = self._decrypt_key(cfg.encrypted_credentials)
        if not api_key:
            return {
                "is_configured": False,
                "masked_key": None,
                "connected_accounts": [],
            }

        if api_key.startswith("ck_"):
            # Real-time dynamic discovery via Composio MCP Gateway
            account_summaries: list[dict[str, Any]] = []
            async with httpx.AsyncClient(timeout=15.0) as client:
                try:
                    resp = await client.post(
                        "https://connect.composio.dev/mcp",
                        headers={
                            "x-consumer-api-key": api_key,
                            "Content-Type": "application/json",
                            "Accept": "application/json, text/event-stream",
                        },
                        json={
                            "jsonrpc": "2.0",
                            "id": 1,
                            "method": "tools/call",
                            "params": {
                                "name": "COMPOSIO_MANAGE_CONNECTIONS",
                                "arguments": {
                                    "toolkits": [
                                        {"name": "googlecalendar", "action": "list"},
                                        {"name": "googledrive", "action": "list"},
                                        {"name": "googlesheets", "action": "list"},
                                        {"name": "office365", "action": "list"},
                                    ]
                                },
                            },
                        },
                    )
                    if resp.status_code == 200:
                        for line in resp.text.split("\n"):
                            if line.startswith("data: "):
                                try:
                                    outer = json.loads(line[6:])
                                    content_text = (
                                        outer.get("result", {})
                                        .get("content", [{}])[0]
                                        .get("text", "{}")
                                    )
                                    inner = json.loads(content_text)
                                    results = inner.get("data", {}).get("results", {})
                                    for app, info in results.items():
                                        accounts = info.get("accounts", [])
                                        is_active = any(
                                            str(acc.get("status", "")).upper() in ("ACTIVE", "CONNECTED")
                                            for acc in accounts
                                        )
                                        account_summaries.append(
                                            {
                                                "id": accounts[0].get("id") if accounts else f"pending-{app}",
                                                "app_name": app.lower(),
                                                "status": "ACTIVE" if is_active else "NOT_CONNECTED",
                                            }
                                        )
                                except Exception:
                                    pass

                    masked_val = (cfg.credentials_hint_json or {}).get("masked_key")
                    if not masked_val and api_key:
                        masked_val = f"ck_...{api_key[-4:]}" if api_key.startswith("ck_") else f"...{api_key[-4:]}"

                    return {
                        "is_configured": True,
                        "masked_key": masked_val,
                        "connected_accounts": account_summaries,
                    }
                except Exception as exc:
                    logger.warning("composio.mcp_status_failed", error=str(exc))
                    return {
                        "is_configured": True,
                        "masked_key": cfg.credentials_hint_json.get("masked_key"),
                        "error": str(exc),
                        "connected_accounts": [],
                    }

        async with httpx.AsyncClient(timeout=15.0) as client:
            try:
                resp = await client.get(
                    f"{COMPOSIO_V3_BASE}/connected_accounts",
                    headers={"x-api-key": api_key},
                    params={"user_ids": str(organization_id), "limit": 100},
                )
                if resp.status_code == 401:
                    return {
                        "is_configured": True,
                        "masked_key": cfg.credentials_hint_json.get("masked_key"),
                        "error": "Invalid Composio API key. Keys start with 'ak_'. Update at /settings.",
                        "connected_accounts": [],
                    }
                if resp.status_code >= 400:
                    return {
                        "is_configured": True,
                        "masked_key": cfg.credentials_hint_json.get("masked_key"),
                        "error": f"Composio error ({resp.status_code})",
                        "connected_accounts": [],
                    }

                items = resp.json().get("items", [])
                account_summaries = []
                for item in items:
                    tk = item.get("toolkit", {})
                    slug = tk.get("slug", "") if isinstance(tk, dict) else str(tk)
                    status_val = item.get("status", "UNKNOWN")
                    account_summaries.append(
                        {
                            "id": str(item.get("id", "")),
                            "app_name": slug.lower(),
                            "status": status_val,
                        }
                    )

                return {
                    "is_configured": True,
                    "masked_key": cfg.credentials_hint_json.get("masked_key"),
                    "connected_accounts": account_summaries,
                }
            except Exception as exc:
                logger.error("composio.fetch_status_failed", error=str(exc))
                return {
                    "is_configured": True,
                    "masked_key": cfg.credentials_hint_json.get("masked_key"),
                    "error": str(exc),
                    "connected_accounts": [],
                }

    async def initiate_connection(
        self,
        organization_id: uuid.UUID,
        app_name: str,
        redirect_url: str | None = None,
    ) -> dict[str, Any]:
        """Generate one-click Google/SaaS OAuth initiation link via Composio v3 API."""
        cfg = await self.get_configuration(organization_id)
        if not cfg:
            raise ValidationDomainError("Composio API key must be configured first")

        api_key = self._decrypt_key(cfg.encrypted_credentials)
        if not api_key:
            raise ValidationDomainError("Composio API key is empty or corrupted. Please re-enter it.")

        clean_app = app_name.strip().lower()

        if api_key.startswith("ck_"):
            # Dynamically request live OAuth connection link from Composio MCP server
            async with httpx.AsyncClient(timeout=15.0) as client:
                try:
                    resp = await client.post(
                        "https://connect.composio.dev/mcp",
                        headers={
                            "x-consumer-api-key": api_key,
                            "Content-Type": "application/json",
                            "Accept": "application/json, text/event-stream",
                        },
                        json={
                            "jsonrpc": "2.0",
                            "id": 2,
                            "method": "tools/call",
                            "params": {
                                "name": "COMPOSIO_MANAGE_CONNECTIONS",
                                "arguments": {
                                    "toolkits": [{"name": clean_app, "action": "add"}]
                                },
                            },
                        },
                    )
                    if resp.status_code == 200:
                        for line in resp.text.split("\n"):
                            if line.startswith("data: "):
                                outer = json.loads(line[6:])
                                content_text = (
                                    outer.get("result", {})
                                    .get("content", [{}])[0]
                                    .get("text", "{}")
                                )
                                inner = json.loads(content_text)
                                redirect_url_val = (
                                    inner.get("data", {})
                                    .get("results", {})
                                    .get(clean_app, {})
                                    .get("redirect_url")
                                )
                                if redirect_url_val:
                                    return {
                                        "app_name": clean_app,
                                        "redirect_url": redirect_url_val,
                                        "connected_account_id": f"mcp_{clean_app}",
                                        "connection_status": "INITIATED",
                                    }
                except Exception as exc:
                    logger.warning("composio.mcp_add_failed", error=str(exc))

            # Fallback to direct dashboard connect if MCP link generation times out
            return {
                "app_name": clean_app,
                "redirect_url": "https://dashboard.composio.dev/~/connect",
                "connected_account_id": "mcp_gateway",
                "connection_status": "REDIRECT_DASHBOARD",
            }

        async with httpx.AsyncClient(timeout=15.0) as client:
            headers = {"x-api-key": api_key}

            # 1. Look up auth config for requested toolkit
            try:
                auth_resp = await client.get(
                    f"{COMPOSIO_V3_BASE}/auth_configs",
                    headers=headers,
                    params={"is_composio_managed": "true", "toolkit_slug": clean_app, "limit": 10},
                )
            except httpx.RequestError as exc:
                raise ValidationDomainError(f"Network error contacting Composio: {exc}") from exc

            if auth_resp.status_code == 401:
                raise ValidationDomainError(
                    "Invalid Composio API key. Composio keys start with 'ak_' or 'oak_'. Please copy your key from https://app.composio.dev/settings"
                )
            if auth_resp.status_code != 200:
                raise ValidationDomainError(
                    f"Composio returned HTTP {auth_resp.status_code}: {auth_resp.text}"
                )

            items = auth_resp.json().get("items", [])
            auth_config_id: str | None = None
            if items:
                auth_config_id = items[0].get("id")

            # Fallback search if not under composio_managed filter
            if not auth_config_id:
                fallback_resp = await client.get(
                    f"{COMPOSIO_V3_BASE}/auth_configs",
                    headers=headers,
                    params={"toolkit_slug": clean_app, "limit": 10},
                )
                fb_items = fallback_resp.json().get("items", []) if fallback_resp.status_code == 200 else []
                if fb_items:
                    auth_config_id = fb_items[0].get("id")

            if not auth_config_id:
                raise ValidationDomainError(
                    f"No active auth configuration found for '{app_name}' on your Composio account."
                )

            # 2. Create link session
            link_body: dict[str, Any] = {
                "auth_config_id": auth_config_id,
                "user_id": str(organization_id),
            }
            if redirect_url:
                link_body["callback_url"] = redirect_url

            link_resp = await client.post(
                f"{COMPOSIO_V3_BASE}/connected_accounts/link",
                headers=headers,
                json=link_body,
            )

            if link_resp.status_code not in (200, 201):
                raise ValidationDomainError(
                    f"Composio failed to create auth link (HTTP {link_resp.status_code}): {link_resp.text}"
                )

            link_data = link_resp.json()
            redirect = link_data.get("redirect_url")
            link_token = link_data.get("link_token")

            return {
                "app_name": app_name.lower(),
                "redirect_url": redirect,
                "connected_account_id": link_token,
                "connection_status": "INITIATED",
            }
