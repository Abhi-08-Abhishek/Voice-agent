from __future__ import annotations

from typing import Any

from livekit.agents import function_tool
from livekit.agents.llm.tool_context import RawFunctionTool

from agent_core.guardrails import GuardrailConfig
from app.core.config import get_settings
from app.db.models.call import CallSession
from app.services.chat_tool_bridge import ChatToolRegistry
from app.services.knowledge_service import KnowledgeService
from app.services.memory_service import MemoryService
from voice_worker.persistence import SessionPersistence


class VoiceToolBridge:
    """Expose the same authorized external actions used by chat to the voice runtime."""

    def __init__(self, persistence: SessionPersistence, guardrails: GuardrailConfig) -> None:
        self._session = persistence.open_session()
        self._guardrails = guardrails
        self._registry: ChatToolRegistry | None = None

    async def setup(self, call_id: Any) -> list[RawFunctionTool]:
        settings = get_settings()
        call = await self._session.get(CallSession, call_id)
        if call is None:
            raise ValueError("Call session does not exist")
        self._registry = ChatToolRegistry(
            session=self._session,
            settings=settings,
            organization_id=call.organization_id,
            agent_id=call.agent_id,
            call_session=call,
            lead_id=call.lead_id,
            phone_e164=None,
            kb_service=KnowledgeService(self._session, settings),
            memory_service=MemoryService(self._session, settings),
            guardrail_cfg=self._guardrails,
            include_builtin=False,
        )
        await self._registry.__aenter__()
        tools = []
        for definition in self._registry.openai_tools:
            spec = definition["function"]

            def bind(name: str):
                async def invoke(arguments: dict[str, Any]) -> str:
                    result, _ = await self._registry.execute(name, arguments)
                    return result

                return invoke

            tools.append(function_tool(bind(spec["name"]), raw_schema=spec))
        return tools

    async def confirm(self, text: str) -> None:
        if self._registry:
            await self._registry.confirm_latest_action(text)

    async def close(self) -> None:
        try:
            if self._registry:
                await self._registry.__aexit__()
        finally:
            await self._session.close()
