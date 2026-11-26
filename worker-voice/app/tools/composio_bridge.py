from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

import structlog
from composio import ComposioToolSet
from livekit.agents import RunContext
from livekit.agents.llm.tool_context import RawFunctionTool

logger = structlog.get_logger(__name__)


class ComposioToolBridge:
    """Dynamically converts connected Composio app actions into LiveKit Function Tools."""

    def __init__(
        self,
        *,
        organization_id: uuid.UUID,
        composio_api_key: str | None,
    ) -> None:
        self._organization_id = organization_id
        self._api_key = (composio_api_key or "").strip()
        self._toolset: ComposioToolSet | None = None

    async def setup(self) -> list[RawFunctionTool[Any, Any]]:
        """Dynamically discover active connected accounts and wrap approved action schemas."""
        if not self._api_key:
            return []

        try:
            # Instantiate ComposioToolSet with tenant entity isolation
            self._toolset = await asyncio.to_thread(
                ComposioToolSet,
                api_key=self._api_key,
                entity_id=str(self._organization_id),
            )

            # Discover real-time connected accounts (zero hardcoded app lists)
            accounts = await asyncio.to_thread(self._toolset.get_connected_accounts)
            active_apps = list(
                {
                    getattr(acc, "appName", "").lower()
                    for acc in accounts
                    if getattr(acc, "status", "").upper() == "ACTIVE"
                    and getattr(acc, "appName", None)
                }
            )

            if not active_apps:
                logger.info(
                    "composio.no_active_accounts_found",
                    organization_id=str(self._organization_id),
                )
                return []

            logger.info(
                "composio.discovered_active_apps",
                apps=active_apps,
                organization_id=str(self._organization_id),
            )

            # Fetch action schemas dynamically for all connected apps
            actions = await asyncio.to_thread(
                self._toolset.get_action_schemas,
                apps=active_apps,
            )

            tools: list[RawFunctionTool[Any, Any]] = []
            for action_model in actions:
                tool = self._wrap_action(action_model)
                if tool:
                    tools.append(tool)

            logger.info("composio.tools_wrapped", count=len(tools))
            return tools

        except Exception as exc:
            logger.warning(
                "composio.bridge_setup_failed",
                error=str(exc),
                organization_id=str(self._organization_id),
            )
            return []

    def _wrap_action(self, action_model: Any) -> RawFunctionTool[Any, Any] | None:
        action_name = getattr(action_model, "name", None)
        if not action_name:
            return None

        description = (
            getattr(action_model, "description", None)
            or f"Execute {action_name} via Composio"
        )
        params_schema = getattr(action_model, "parameters", None) or {
            "type": "object",
            "properties": {},
        }

        toolset = self._toolset
        org_id_str = str(self._organization_id)

        async def _execute_action(context: RunContext, **kwargs: Any) -> str:
            _ = context
            logger.info("composio.executing_action", action=action_name)
            try:
                if not toolset:
                    return json.dumps({"error": "Composio toolset is not initialized"})

                res = await asyncio.to_thread(
                    toolset.execute_action,
                    action=action_name,
                    params=kwargs,
                    entity_id=org_id_str,
                )
                return json.dumps(res, ensure_ascii=False)
            except Exception as e:
                logger.error("composio.action_execution_failed", action=action_name, error=str(e))
                return json.dumps({"error": str(e), "action": action_name})

        # Return dynamic LiveKit RawFunctionTool
        return RawFunctionTool(
            name=action_name,
            description=description,
            parameters=params_schema,
            callable=_execute_action,
        )
