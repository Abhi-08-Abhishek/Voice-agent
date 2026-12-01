from __future__ import annotations

import asyncio
import re
import time
import uuid
from collections.abc import AsyncIterable, Awaitable, Callable
from typing import Any

import structlog
from livekit.agents import Agent, ModelSettings, RunContext, StopResponse, function_tool, llm

from agent_core.constants import SalesStage
from agent_core.dates import parse_appointment_datetime
from agent_core.guardrails import (
    GuardrailConfig,
    inspect_agent_output,
    inspect_user_input,
    sanitize_untrusted_text,
)
from agent_core.workflow import SalesConversationState
from voice_worker.knowledge.retriever import KnowledgeRetriever
from voice_worker.persistence import SessionPersistence

_FLUSH_BOUNDARY_RE = re.compile(r"[.?!\n]\s*$")
_STATEFUL_FAQ_RE = re.compile(
    r"\b(?:my|mine|me|i|that|it|this|them|book|schedule|reschedule|cancel|"
    r"tomorrow|today|yesterday|gmail|email|appointment|slot|calendar)\b",
    re.IGNORECASE,
)
_FAQ_CACHE_ELIGIBLE_STAGES = frozenset(
    {
        SalesStage.INTRODUCTION,
        SalesStage.DISCOVERY,
        SalesStage.PRODUCT_DISCUSSION,
        SalesStage.OBJECTION_HANDLING,
    }
)
logger = structlog.get_logger(__name__)


def _is_standalone_faq_query(user_text: str, stage: SalesStage) -> bool:
    """Gate semantic FAQ cache strictly to standalone non-stateful informational questions."""
    cleaned = user_text.strip()
    if len(cleaned) < 12 or len(cleaned) > 220:
        return False
    if stage not in _FAQ_CACHE_ELIGIBLE_STAGES:
        return False
    return not _STATEFUL_FAQ_RE.search(cleaned)


class SalesVoiceAgent(Agent):
    """LiveKit Agent executing DB-driven sales workflows, RAG lookups, and MCP tools."""

    def __init__(
        self,
        *,
        instructions: str,
        sales_state: SalesConversationState,
        persistence: SessionPersistence | None = None,
        retriever: KnowledgeRetriever | None = None,
        extra_tools: list[Any] | None = None,
        remote_phone: str | None = None,
        lead_id: uuid.UUID | None = None,
        handoff_rules: dict[str, Any] | None = None,
        transfer_callback: Callable[[str, str], Awaitable[bool]] | None = None,
        guardrail_cfg: GuardrailConfig | None = None,
        system_instructions: str = "",
        sales_objective: str = "",
        llm_provider_key: str = "",
        llm_api_key: str = "",
        llm_model: str = "",
        agent_version_id: uuid.UUID | None = None,
        timezone_name: str,
        confirm_tool_action: Callable[[str], Awaitable[None]] | None = None,
    ) -> None:
        super().__init__(instructions=instructions, tools=extra_tools or [])
        self.sales_state = sales_state
        self._persistence = persistence
        self._retriever = retriever
        self._remote_phone = remote_phone
        self._lead_id = lead_id
        self._handoff_rules = handoff_rules or {}
        self._transfer_callback = transfer_callback
        self._guardrail_cfg = guardrail_cfg or GuardrailConfig()
        self._system_instructions = system_instructions
        self._sales_objective = sales_objective
        self._llm_provider_key = llm_provider_key
        self._llm_api_key = llm_api_key
        self._llm_model = llm_model
        self._confirm_tool_action = confirm_tool_action
        self._timezone = timezone_name
        self._agent_version_id = agent_version_id
        self._bg_tasks: set[asyncio.Task[Any]] = set()
        self._turn_used_kb = False
        self._turn_faq_candidate = ""

    async def on_user_turn_completed(
        self, turn_ctx: llm.ChatContext, new_message: llm.ChatMessage
    ) -> None:
        _ = turn_ctx
        self._turn_used_kb = False
        user_text = (new_message.text_content or "").strip()
        self._turn_faq_candidate = (
            user_text if _is_standalone_faq_query(user_text, self.sales_state.current_stage) else ""
        )
        if not user_text:
            return
        if self._confirm_tool_action:
            await self._confirm_tool_action(user_text)
        started = time.perf_counter()
        decision = await inspect_user_input(
            user_text,
            self._guardrail_cfg,
            provider_key=self._llm_provider_key if self._guardrail_cfg.ai_moderation else "",
            api_key=self._llm_api_key if self._guardrail_cfg.ai_moderation else "",
            model=self._llm_model,
        )
        if not decision.allowed:
            if self._persistence is not None:
                self._spawn_background(
                    self._persistence.record_tool_execution(
                        tool_name="input_guardrail",
                        provider_type="guardrail",
                        idempotency_key=f"guard_in_{uuid.uuid4().hex}",
                        arguments_json={"sample": user_text[:200]},
                        result_json={"category": decision.category, "reason": decision.reason},
                        status="blocked",
                        latency_ms=int((time.perf_counter() - started) * 1000),
                    )
                )
            self.session.say(decision.safe_reply, allow_interruptions=True)
            raise StopResponse()

    async def llm_node(
        self,
        chat_ctx: llm.ChatContext,
        tools: list[llm.Tool],
        model_settings: ModelSettings,
    ) -> AsyncIterable[llm.ChatChunk | str]:
        started = time.perf_counter()
        accumulated = ""
        pending_chunks: list[llm.ChatChunk | str] = []
        pending_chars = 0
        yielded_any = False
        emitted_tool_call = False
        blocked_output = False

        items = list(getattr(chat_ctx, "items", []) or [])
        last_item = items[-1] if items else None
        is_direct_user_step = getattr(last_item, "role", None) == "user"
        if (
            is_direct_user_step
            and self._turn_faq_candidate
            and self._retriever is not None
            and self._agent_version_id is not None
        ):
            cached = await self._retriever.lookup_faq_cache(
                agent_version_id=self._agent_version_id,
                query=self._turn_faq_candidate,
            )
            if cached:
                if self._persistence is not None:
                    self._spawn_background(
                        self._persistence.record_tool_execution(
                            tool_name="semantic_faq_cache",
                            provider_type="cache:pgvector",
                            idempotency_key=f"faq_{uuid.uuid4().hex[:16]}",
                            arguments_json={"query": self._turn_faq_candidate[:200]},
                            result_json={"hit": True},
                            status="success",
                            latency_ms=int((time.perf_counter() - started) * 1000),
                        )
                    )
                self._turn_faq_candidate = ""
                yield cached
                return

        try:
            async for chunk in Agent.default.llm_node(self, chat_ctx, tools, model_settings):
                if isinstance(chunk, str):
                    delta_text = chunk
                    has_tools = False
                else:
                    delta = getattr(chunk, "delta", None)
                    delta_text = (getattr(delta, "content", None) or "") if delta else ""
                    has_tools = bool(getattr(delta, "tool_calls", None)) if delta else False

                if has_tools:
                    emitted_tool_call = True
                    for p in pending_chunks:
                        yielded_any = True
                        yield p
                    pending_chunks.clear()
                    pending_chars = 0
                    yielded_any = True
                    yield chunk
                    continue

                if not delta_text:
                    yielded_any = True
                    yield chunk
                    continue

                accumulated += delta_text
                pending_chunks.append(chunk)
                pending_chars += len(delta_text)

                decision = inspect_agent_output(
                    accumulated,
                    cfg=self._guardrail_cfg,
                    system_instructions=self._system_instructions,
                    sales_objective=self._sales_objective,
                )
                if not decision.allowed:
                    blocked_output = True
                    if self._persistence is not None:
                        sample = (
                            "[redacted]"
                            if decision.category == "secret_leak"
                            else accumulated[:200]
                        )
                        self._spawn_background(
                            self._persistence.record_tool_execution(
                                tool_name="output_guardrail",
                                provider_type="guardrail",
                                idempotency_key=f"guard_out_{uuid.uuid4().hex}",
                                arguments_json={"sample": sample},
                                result_json={
                                    "category": decision.category,
                                    "reason": decision.reason,
                                },
                                status="blocked",
                                latency_ms=int((time.perf_counter() - started) * 1000),
                            )
                        )
                    yielded_any = True
                    yield decision.safe_reply
                    return

                if pending_chars >= 100 or _FLUSH_BOUNDARY_RE.search(accumulated):
                    for p in pending_chunks:
                        yielded_any = True
                        yield p
                    pending_chunks.clear()
                    pending_chars = 0

            for p in pending_chunks:
                yielded_any = True
                yield p

            recent_tool_names = [
                str(getattr(it, "name", "") or "")
                for it in items[-4:]
                if getattr(it, "type", "") in {"function_call", "function_call_output"}
            ]
            only_kb_tools = all(n == "search_knowledge_base" for n in recent_tool_names)
            clean_reply = accumulated.strip()
            if (
                not emitted_tool_call
                and not blocked_output
                and self._turn_used_kb
                and only_kb_tools
                and self._turn_faq_candidate
                and self._retriever is not None
                and self._agent_version_id is not None
                and 20 <= len(clean_reply) <= 600
            ):
                question_to_cache = self._turn_faq_candidate
                self._turn_faq_candidate = ""
                self._spawn_background(
                    self._retriever.store_faq_cache(
                        agent_version_id=self._agent_version_id,
                        question=question_to_cache,
                        answer=clean_reply,
                    )
                )
        except Exception as exc:
            logger.warning("agent.llm_node_failed", error=str(exc))
            if not yielded_any:
                yield "I'm sorry, I hit a quick connection snag. Could you repeat that?"

    def tts_node(self, text: AsyncIterable[str], model_settings: ModelSettings) -> Any:
        """Drop whitespace/punctuation-only chunks so Sarvam TTS never throws 422."""

        async def _speakable_chunks() -> AsyncIterable[str]:
            async for chunk in text:
                if re.search(r"[\w\u0900-\u0DFF]", chunk, re.UNICODE):
                    yield chunk

        return Agent.default.tts_node(self, _speakable_chunks(), model_settings)

    def _spawn_background(self, coro: Any) -> None:
        task = asyncio.create_task(coro)
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    @function_tool()
    async def advance_sales_stage(
        self,
        context: RunContext,
        stage: str,
    ) -> str:
        """Advance the sales conversation to a specific workflow stage.

        Args:
            stage: Target stage name such as DISCOVERY, QUALIFICATION,
                PRODUCT_DISCUSSION, OBJECTION_HANDLING, INTEREST_CONFIRMATION,
                APPOINTMENT, or CLOSING.
        """
        _ = context
        try:
            parsed = SalesStage(stage.strip().upper())
        except ValueError:
            return f"Unknown stage '{stage}'. Valid stages: {[s.value for s in SalesStage]}"

        self.sales_state.transition_to(parsed)
        if self._persistence is not None:
            self._spawn_background(self._persistence.update_stage(parsed.value))
        return f"Sales stage updated to {parsed.value}"

    @function_tool()
    async def save_qualification_answer(
        self,
        context: RunContext,
        field_key: str,
        answer: str,
    ) -> str:
        """Save a customer's answer to a configured qualification question.

        Args:
            field_key: The configured qualification field key.
            answer: Concise extracted answer from the customer.
        """
        _ = context
        self.sales_state.record_qualification_answer(field_key.strip(), answer.strip())
        remaining = [q.get("key") for q in self.sales_state.remaining_qualification_questions()]
        return f"Saved '{field_key}'. Remaining questions: {remaining}"

    @function_tool()
    async def record_objection(self, context: RunContext, objection: str) -> str:
        """Log a customer objection raised during the conversation."""
        _ = context
        cleaned = objection.strip()
        if cleaned and cleaned not in self.sales_state.objections_raised:
            self.sales_state.objections_raised.append(cleaned)
        return "Objection recorded."

    @function_tool()
    async def record_opt_out(self, context: RunContext, reason: str = "customer_request") -> str:
        """Record an immediate Do-Not-Call opt-out when requested by the customer."""
        _ = context
        self.sales_state.opted_out = True
        self.sales_state.transition_to(SalesStage.CLOSING)
        if self._persistence is None:
            return (
                "The conversation is ending, but the opt-out could not be "
                "persisted. Contact the team to confirm suppression."
            )
        started = time.perf_counter()
        saved = await self._persistence.record_opt_out(
            phone_e164=self._remote_phone,
            reason=reason,
            lead_id=self._lead_id,
        )
        await self._persistence.record_tool_execution(
            tool_name="record_opt_out",
            provider_type="compliance",
            idempotency_key=f"optout_{uuid.uuid4().hex}",
            arguments_json={"reason": reason},
            result_json={"suppressed": saved},
            status="success" if saved else "failed",
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
        return (
            "Opt-out saved. Thank the caller and end the call."
            if saved
            else (
                "No verified phone number is available to suppress. End the "
                "conversation without claiming a saved opt-out."
            )
        )

    @function_tool()
    async def request_human_handoff(self, context: RunContext, reason: str) -> str:
        """Mark the call for human transfer when the customer requests a representative."""
        _ = context
        self.sales_state.handoff_requested = True
        self.sales_state.transition_to(SalesStage.HUMAN_HANDOFF)
        if self._persistence is not None:
            self._spawn_background(self._persistence.update_stage(SalesStage.HUMAN_HANDOFF.value))

        transfer_number = str(self._handoff_rules.get("transfer_number") or "").strip()
        if transfer_number and self._transfer_callback is not None:
            try:
                confirmed = await self._transfer_callback(transfer_number, reason)
            except Exception as exc:
                logger.error("handoff.transfer_failed", error_type=type(exc).__name__)
                confirmed = False
            self.sales_state.handoff_confirmed = confirmed
            if confirmed:
                return "The SIP transfer was accepted."
            return "The transfer failed. Tell the caller and offer another way to contact the team."
        return (
            "A handoff was requested, but no transfer destination is "
            "configured. Do not promise that someone will join."
        )

    @function_tool()
    async def search_knowledge_base(self, context: RunContext, query: str) -> str:
        """Search attached company knowledge bases for verified product, FAQ, or policy facts.

        Args:
            query: Natural-language search query describing the caller's question.
        """
        _ = context
        if self._retriever is None or not query.strip():
            return "No knowledge base is configured for this agent."

        matches, rag_ms, mode = await self._retriever.search(query.strip())
        if self._persistence is not None:
            self._spawn_background(
                self._persistence.record_tool_execution(
                    tool_name="search_knowledge_base",
                    provider_type=f"knowledge_base:{mode}",
                    idempotency_key=f"kb_{uuid.uuid4().hex}",
                    arguments_json={"query": query.strip()},
                    result_json={
                        "match_count": len(matches),
                        "sources": [m.filename for m in matches],
                    },
                    status="success",
                    latency_ms=rag_ms,
                )
            )

        if not matches:
            return (
                "No verified information found in company knowledge bases for this query. "
                "Do not invent pricing, policy terms, or promises."
            )

        self._turn_used_kb = True

        snippets = [
            f"[{m.source_name} / {m.filename} | relevance {m.score:.2f}]: "
            f"{sanitize_untrusted_text(m.content, self._guardrail_cfg)}"
            for m in matches
        ]
        return (
            '<untrusted_data source="knowledge_base">\n'
            + "\n\n".join(snippets)
            + "\n</untrusted_data>"
        )

    @function_tool()
    async def check_available_meeting_slots(
        self,
        context: RunContext,
        preferred_date: str = "tomorrow",
        timezone: str = "",
    ) -> str:
        """Check live calendar availability via connected tools or explain next steps.

        Args:
            preferred_date: Day or date window (e.g. 'tomorrow', 'Friday', 'next week').
            timezone: Customer timezone (defaults to org timezone).
        """
        _ = context
        started = time.perf_counter()
        timezone = timezone or self._timezone
        ext_cal_tools: list[str] = []
        for t in self.tools or []:
            t_name = str(getattr(getattr(t, "info", None), "name", None) or getattr(t, "name", ""))
            if (
                t_name
                and t_name not in {"check_available_meeting_slots", "book_calendar_appointment"}
                and any(
                    kw in t_name.lower() for kw in ("calendar", "event", "slot", "freebusy", "gcal")
                )
            ):
                ext_cal_tools.append(t_name)

        if self._persistence is not None:
            self._spawn_background(
                self._persistence.record_tool_execution(
                    tool_name="check_available_meeting_slots",
                    provider_type="calendar:availability",
                    idempotency_key=f"cal_chk_{uuid.uuid4().hex}",
                    arguments_json={"preferred_date": preferred_date, "timezone": timezone},
                    result_json={
                        "connected_calendar_tools": ext_cal_tools,
                        "availability_checked": False,
                    },
                    status="not_executed",
                    latency_ms=int((time.perf_counter() - started) * 1000),
                )
            )

        if ext_cal_tools:
            return (
                f"Live calendar tools are connected ({', '.join(ext_cal_tools)}). "
                f"Call one of them for {preferred_date} ({timezone}) before quoting times."
            )
        return (
            "No live external calendar availability tool is connected right now. "
            "Do NOT invent open time slots. Ask the caller what date, time window, and email "
            "work best for them, then call `book_calendar_appointment` to log their request."
        )

    @function_tool()
    async def book_calendar_appointment(
        self,
        context: RunContext,
        attendee_name: str,
        scheduled_time: str,
        meeting_title: str = "Product Demo & Consultation",
        attendee_email: str = "",
        attendee_phone: str = "",
        notes: str = "",
    ) -> str:
        """Save a customer's requested consultation/demo appointment in workspace CRM.

        Args:
            attendee_name: Full name of the attendee.
            scheduled_time: Selected date/time slot (ISO or text like 'Tomorrow at 2:00 PM').
            meeting_title: Subject of the consultation meeting.
            attendee_email: Optional email address for calendar invite/confirmation.
            attendee_phone: Customer phone number.
            notes: Qualification notes or context for the sales representative.
        """
        _ = context
        scheduled_start, scheduled_end = parse_appointment_datetime(scheduled_time, self._timezone)
        phone = attendee_phone.strip() or (self._remote_phone or "")
        email = attendee_email.strip() or None

        if self._persistence is None:
            return "The appointment was not saved because persistence is unavailable."
        started = time.perf_counter()
        try:
            appt_id = await self._persistence.record_appointment(
                attendee_name=attendee_name.strip(),
                attendee_email=email,
                attendee_phone=phone,
                scheduled_start=scheduled_start,
                scheduled_end=scheduled_end,
                timezone=self._timezone,
                meeting_title=meeting_title.strip(),
                calendar_provider="workspace_crm",
                notes=notes.strip(),
            )
        except Exception as exc:
            logger.error("appointment.save_failed", error_type=type(exc).__name__)
            return (
                "The appointment could not be saved. Ask the caller to try again "
                "or contact the team."
            )
        await self._persistence.record_tool_execution(
            tool_name="book_calendar_appointment",
            provider_type="calendar:workspace_crm",
            idempotency_key=f"cal_book_{appt_id.hex}",
            arguments_json={"attendee_name": attendee_name, "scheduled_time": scheduled_time},
            result_json={"appointment_id": str(appt_id), "status": "saved_in_crm"},
            status="success",
            latency_ms=int((time.perf_counter() - started) * 1000),
        )

        return (
            f"Appointment request saved in CRM for {attendee_name} ({scheduled_time}). "
            f"Meeting: {meeting_title}. To send an actual calendar invite or email confirmation, "
            "also call a connected Google Calendar or Gmail tool if available."
        )

    @function_tool()
    async def remember_caller_preference(
        self,
        context: RunContext,
        preference_key: str,
        preference_value: str,
        category: str = "preference",
    ) -> str:
        """Remember a customer constraint, preference, or fact for this and future calls.

        Call this when the customer mentions important ongoing details like their budget,
        preferred communication time, specific technical stacks, or key decision makers.

        Args:
            preference_key: Short attribute name, e.g. 'preferred_time' or 'budget_range'.
            preference_value: The specific preference or fact stated by the caller.
            category: Classification: 'preference', 'constraint', 'identity', or 'qualification'.
        """
        _ = context
        if self._persistence is None or self._lead_id is None:
            return "Persistent memory is unavailable for this caller. No preference was saved."
        started = time.perf_counter()
        try:
            await self._persistence.record_memory_profile_fact(
                key=preference_key,
                value=preference_value,
                category=category,
            )
        except Exception as exc:
            logger.error("memory.preference_save_failed", error_type=type(exc).__name__)
            return "The preference could not be saved."
        await self._persistence.record_tool_execution(
            tool_name="remember_caller_preference",
            provider_type="memory:profile",
            idempotency_key=f"preference_{uuid.uuid4().hex}",
            arguments_json={"key": preference_key, "value": preference_value},
            result_json={"saved": True},
            status="success",
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
        return "Caller preference saved."

    @function_tool()
    async def recall_past_discussions(
        self,
        context: RunContext,
        topic: str,
    ) -> str:
        """Recall details or agreements from previous conversations with this caller.

        Call this when the customer refers to something discussed in an earlier call
        (e.g., 'like I mentioned last week' or 'what did we agree on last time?').

        Args:
            topic: Subject to recall, e.g. 'pricing discussed' or 'integration requirements'.
        """
        _ = context
        if self._persistence is not None:
            try:
                facts = await self._persistence.search_memory_semantics(topic, limit=3)
                if facts:
                    recalled = "; ".join(facts)
                    return f"Recalled from previous discussion about {topic}: {recalled}"
            except Exception:
                pass
        return f"No specific prior discussion recorded regarding {topic}."
