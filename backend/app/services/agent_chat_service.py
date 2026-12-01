from __future__ import annotations

import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from agent_core.guardrails import (
    GuardrailConfig,
    GuardrailDecision,
    inspect_agent_output,
    inspect_user_input,
    parse_guardrail_config,
)
from agent_core.prompts import build_chat_system_prompt
from app.core.config import Settings
from app.core.exceptions import NotFoundError, ValidationDomainError
from app.db.models.call import CallSession, ToolExecution, TranscriptSegment
from app.repositories.agent_repo import AgentRepository
from app.repositories.call_repo import CallRepository
from app.schemas.knowledge import KnowledgeGraphMatchOut, KnowledgeSearchMatchOut
from app.services.chat_tool_bridge import ChatToolRegistry
from app.services.knowledge_service import KnowledgeService
from app.services.llm_client import (
    ExecutedToolRecord,
    invoke_llm_with_tools,
    normalize_chat_model,
    resolve_org_llm_credentials,
)
from app.services.memory_service import MemoryService

logger = structlog.get_logger(__name__)

_MAX_PRICE_RE = re.compile(
    r"\b(?:under|below|less than|upto|up "
    r"to|max|within|<=)\s*(?:₹|rs\.?|inr|\$|usd)?\s*(\d[\d,]*(?:\.\d+)?)\b",
    re.IGNORECASE,
)


@dataclass(slots=True)
class ChatCard:
    entity_key: str
    title: str
    subtitle: str
    entity_type: str
    price: float | None = None
    currency: str | None = None
    in_stock: bool | None = None
    action_url: str | None = None
    relations: list[dict[str, Any]] = field(default_factory=list)


@dataclass(slots=True)
class ChatTurnOutput:
    call_session_id: uuid.UUID
    reply: str
    cards: list[ChatCard]
    retrieval_mode: str
    rag_ms: int
    vector_ms: int
    graph_ms: int
    vector_hits: list[KnowledgeSearchMatchOut]
    graph_hits: list[KnowledgeGraphMatchOut]
    memory_hydrated: bool
    llm_provider: str
    llm_model: str
    latency_ms: int
    tools_used: list[ExecutedToolRecord] = field(default_factory=list)


def _extract_max_price(text: str) -> float | None:
    match = _MAX_PRICE_RE.search(text)
    if not match:
        return None
    raw = match.group(1).replace(",", "")
    try:
        return float(raw)
    except ValueError:
        return None


class AgentChatService:
    """Unified runtime for Dashboard Chat Testing and Public Website Chat Widget."""

    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self._session = session
        self._settings = settings
        self._agent_repo = AgentRepository(session)
        self._call_repo = CallRepository(session)
        self._kb_service = KnowledgeService(session, settings)
        self._memory_service = MemoryService(session, settings)

    @staticmethod
    def _build_system_prompt(
        *,
        agent_name: str,
        system_instructions: str,
        sales_objective: str,
        conversation_rules: list[str],
        memory_context: str,
        vector_hits: list[KnowledgeSearchMatchOut],
        graph_hits: list[KnowledgeGraphMatchOut],
        available_tool_names: list[str],
        guardrail_cfg: GuardrailConfig | None = None,
    ) -> str:
        graph_lines: list[str] = []
        for item in graph_hits:
            price_txt = (
                f" | Price: {item.currency or ''}{item.price}" if item.price is not None else ""
            )
            stock_txt = (
                " | Stock: In Stock"
                if item.in_stock is True
                else (" | Stock: Out of Stock" if item.in_stock is False else "")
            )
            rel_txt = ""
            if item.relations:
                rel_summary = ", ".join(
                    f"{r.relation} -> {r.name or r.entity_key}" for r in item.relations[:4]
                )
                rel_txt = f" | Connected: {rel_summary}"
            url_txt = f" | URL: {item.action_url}" if item.action_url else ""
            graph_lines.append(
                f"- [{item.entity_type}] {item.name}{price_txt}{stock_txt}: "
                f"{item.summary}{rel_txt}{url_txt}"
            )

        vector_lines = [f"- ({m.filename}): {m.content}" for m in vector_hits]
        return build_chat_system_prompt(
            agent_name=agent_name,
            system_instructions=system_instructions,
            sales_objective=sales_objective,
            conversation_rules=conversation_rules,
            memory_context=memory_context,
            graph_lines=graph_lines,
            vector_lines=vector_lines,
            available_tool_names=available_tool_names,
            guardrail_cfg=guardrail_cfg,
        )

    def _record_guardrail_audit(
        self,
        *,
        organization_id: uuid.UUID,
        call_session_id: uuid.UUID,
        stage: str,
        decision: GuardrailDecision,
        sample: str,
        latency_ms: int,
    ) -> ExecutedToolRecord:
        tool_name = f"{stage}_guardrail"
        self._session.add(
            ToolExecution(
                call_session_id=call_session_id,
                organization_id=organization_id,
                tool_name=tool_name,
                provider_type="guardrail",
                idempotency_key=f"guard_{uuid.uuid4().hex}",
                arguments_json={"sample": sample[:200]},
                result_json={"category": decision.category, "reason": decision.reason},
                status="blocked",
                latency_ms=latency_ms,
            )
        )
        return ExecutedToolRecord(
            tool_name=tool_name,
            provider_type="guardrail",
            status="blocked",
            latency_ms=latency_ms,
        )

    def _persist_turn_segments(
        self,
        *,
        organization_id: uuid.UUID,
        call_session_id: uuid.UUID,
        next_seq: int,
        user_text: str,
        reply_text: str,
        elapsed_ms: int,
    ) -> None:
        self._call_repo.add_transcript_segment(
            TranscriptSegment(
                call_session_id=call_session_id,
                organization_id=organization_id,
                sequence_num=next_seq,
                speaker="caller",
                text=user_text,
                is_final=True,
                timestamp_ms=elapsed_ms,
            )
        )
        self._call_repo.add_transcript_segment(
            TranscriptSegment(
                call_session_id=call_session_id,
                organization_id=organization_id,
                sequence_num=next_seq + 1,
                speaker="agent",
                text=reply_text,
                is_final=True,
                timestamp_ms=elapsed_ms,
            )
        )

    async def run_turn(
        self,
        *,
        organization_id: uuid.UUID,
        agent_id: uuid.UUID,
        message: str,
        direction: str,
        call_session_id: uuid.UUID | None = None,
        lead_id: uuid.UUID | None = None,
        phone_e164: str | None = None,
    ) -> ChatTurnOutput:
        """Execute one chat turn with shared KB (Vector+Neo4j), 4-Tier Memory, and real LLM."""
        started = time.perf_counter()
        agent = await self._agent_repo.get_agent(
            organization_id, agent_id, with_active_version=True
        )
        if not agent or not agent.active_version:
            raise NotFoundError("Agent or active version not found")
        version = agent.active_version

        call_session: CallSession | None = None
        if call_session_id is not None:
            call_session = await self._call_repo.get_call(organization_id, call_session_id)
            if (
                not call_session
                or call_session.agent_id != agent.id
                or call_session.direction != direction
            ):
                raise NotFoundError("Chat session not found for this agent")
            if call_session.status != "in_progress" or call_session.termination_reason in {
                "data_erased",
                "data_expired",
            }:
                raise ValidationDomainError("This conversation has ended")
        else:
            new_id = uuid.uuid4()
            call_session = CallSession(
                id=new_id,
                organization_id=organization_id,
                agent_id=agent.id,
                agent_version_id=version.id,
                lead_id=lead_id,
                from_number=phone_e164,
                direction=direction,
                livekit_room_name=f"chat-{organization_id.hex[:8]}-{new_id.hex[:12]}",
                current_stage="INTRODUCTION",
                status="in_progress",
            )
            self._call_repo.add_call_session(call_session)
            await self._session.flush()

        existing_segments = await self._call_repo.list_transcripts(organization_id, call_session.id)
        next_seq = (existing_segments[-1].sequence_num + 1) if existing_segments else 1

        guardrail_cfg = parse_guardrail_config(version.fallback_behavior_json)
        resolved_creds: tuple[str, str, str] | None = None
        if guardrail_cfg.ai_moderation:
            resolved_creds = await resolve_org_llm_credentials(
                self._session,
                self._settings,
                organization_id=organization_id,
                provider_id=version.llm_provider_id,
                provider_key=version.llm_provider_key,
            )

        input_decision = await inspect_user_input(
            message,
            guardrail_cfg,
            provider_key=resolved_creds[0] if resolved_creds else "",
            api_key=resolved_creds[1] if resolved_creds else "",
            model=normalize_chat_model(
                resolved_creds[0],
                resolved_creds[2]
                if version.engine_mode == "realtime_multimodal"
                else version.llm_model,
            )
            if resolved_creds
            else "",
        )
        if not input_decision.allowed:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            guard_rec = self._record_guardrail_audit(
                organization_id=organization_id,
                call_session_id=call_session.id,
                stage="input",
                decision=input_decision,
                sample=message,
                latency_ms=elapsed_ms,
            )
            self._persist_turn_segments(
                organization_id=organization_id,
                call_session_id=call_session.id,
                next_seq=next_seq,
                user_text=message.strip(),
                reply_text=input_decision.safe_reply,
                elapsed_ms=elapsed_ms,
            )
            await self._session.commit()
            return ChatTurnOutput(
                call_session_id=call_session.id,
                reply=input_decision.safe_reply,
                cards=[],
                retrieval_mode="guardrail_blocked",
                rag_ms=0,
                vector_ms=0,
                graph_ms=0,
                vector_hits=[],
                graph_hits=[],
                memory_hydrated=False,
                llm_provider=version.llm_provider_key,
                llm_model=version.llm_model,
                latency_ms=elapsed_ms,
                tools_used=[guard_rec],
            )

        max_price = _extract_max_price(message)
        kb_res = await self._kb_service.search_agent_knowledge(
            organization_id=organization_id,
            agent_id=agent.id,
            query=message,
            top_k=5,
            max_price=max_price,
        )

        effective_lead = lead_id or call_session.lead_id
        effective_phone = phone_e164 or call_session.from_number
        memory_context = await self._memory_service.build_caller_context(
            organization_id,
            lead_id=effective_lead,
            phone_e164=effective_phone,
            query=message,
        )

        provider_key, api_key, text_model = resolved_creds or await resolve_org_llm_credentials(
            self._session,
            self._settings,
            organization_id=organization_id,
            provider_id=version.llm_provider_id,
            provider_key=version.llm_provider_key,
        )

        async with ChatToolRegistry(
            session=self._session,
            settings=self._settings,
            organization_id=organization_id,
            agent_id=agent.id,
            call_session=call_session,
            lead_id=effective_lead,
            phone_e164=effective_phone,
            kb_service=self._kb_service,
            memory_service=self._memory_service,
            guardrail_cfg=guardrail_cfg,
        ) as tool_registry:
            await tool_registry.confirm_latest_action(message)
            sys_prompt = self._build_system_prompt(
                agent_name=agent.name,
                system_instructions=version.system_instructions,
                sales_objective=version.sales_objective,
                conversation_rules=list(version.conversation_rules_json or []),
                memory_context=memory_context,
                vector_hits=kb_res.matches,
                graph_hits=kb_res.graph_matches,
                available_tool_names=tool_registry.tool_names,
                guardrail_cfg=guardrail_cfg,
            )

            timezone = await self._call_repo.get_timezone(organization_id, effective_lead)
            sys_prompt += (
                f"\nCurrent local time: {datetime.now(ZoneInfo(timezone)).isoformat()} "
                f"({timezone}). "
                "Ask for clarification for ambiguous dates or times."
            )

            llm_messages: list[dict[str, Any]] = [{"role": "system", "content": sys_prompt}]
            for seg in existing_segments[-14:]:
                role = "assistant" if seg.speaker == "agent" else "user"
                llm_messages.append({"role": role, "content": seg.text})
            llm_messages.append({"role": "user", "content": message.strip()})

            chat_model = normalize_chat_model(
                provider_key,
                text_model if version.engine_mode == "realtime_multimodal" else version.llm_model,
            )
            turn_res = await invoke_llm_with_tools(
                provider_key=provider_key,
                api_key=api_key,
                model=chat_model,
                temperature=float(version.temperature),
                messages=llm_messages,
                tools=tool_registry.openai_tools,
                tool_executor=tool_registry.execute,
            )
            reply = turn_res.content
            executed_tools = list(turn_res.executed_tools)
            merged_graph_hits = list(kb_res.graph_matches)
            seen_keys = {g.entity_key for g in merged_graph_hits}
            for extra in tool_registry.extra_graph_hits:
                if extra.entity_key not in seen_keys:
                    seen_keys.add(extra.entity_key)
                    merged_graph_hits.append(extra)

        output_decision = inspect_agent_output(
            reply,
            cfg=guardrail_cfg,
            system_instructions=version.system_instructions,
            sales_objective=version.sales_objective,
        )
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        if not output_decision.allowed:
            raw_reply = reply
            reply = output_decision.safe_reply
            merged_graph_hits = []
            executed_tools.append(
                self._record_guardrail_audit(
                    organization_id=organization_id,
                    call_session_id=call_session.id,
                    stage="output",
                    decision=output_decision,
                    sample="[redacted]" if output_decision.category == "secret_leak" else raw_reply,
                    latency_ms=elapsed_ms,
                )
            )

        self._persist_turn_segments(
            organization_id=organization_id,
            call_session_id=call_session.id,
            next_seq=next_seq,
            user_text=message.strip(),
            reply_text=reply,
            elapsed_ms=elapsed_ms,
        )
        await self._session.commit()

        cards = [
            ChatCard(
                entity_key=g.entity_key,
                title=g.name,
                subtitle=g.summary,
                entity_type=g.entity_type,
                price=g.price,
                currency=g.currency,
                in_stock=g.in_stock,
                action_url=g.action_url,
                relations=[r.model_dump() for r in g.relations[:4]],
            )
            for g in merged_graph_hits
            if g.entity_type not in ("document",)
        ][:4]

        return ChatTurnOutput(
            call_session_id=call_session.id,
            reply=reply,
            cards=cards,
            retrieval_mode=kb_res.retrieval_mode,
            rag_ms=kb_res.rag_ms,
            vector_ms=kb_res.vector_ms,
            graph_ms=kb_res.graph_ms,
            vector_hits=kb_res.matches,
            graph_hits=merged_graph_hits,
            memory_hydrated=bool(memory_context),
            llm_provider=provider_key,
            llm_model=version.llm_model,
            latency_ms=elapsed_ms,
            tools_used=executed_tools,
        )
