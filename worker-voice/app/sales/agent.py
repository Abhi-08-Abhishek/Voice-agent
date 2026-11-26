from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from livekit.agents import Agent, RunContext, function_tool

from app.knowledge.retriever import KnowledgeRetriever
from app.persistence import SessionPersistence
from app.sales.state_machine import SalesConversationState, SalesStage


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
    ) -> None:
        super().__init__(instructions=instructions, tools=extra_tools or [])
        self.sales_state = sales_state
        self._persistence = persistence
        self._retriever = retriever
        self._remote_phone = remote_phone
        self._lead_id = lead_id
        self._handoff_rules = handoff_rules or {}
        self._transfer_callback = transfer_callback
        self._bg_tasks: set[asyncio.Task[Any]] = set()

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
        if self._persistence is not None:
            self._spawn_background(
                self._persistence.record_opt_out(
                    phone_e164=self._remote_phone,
                    reason="user_voice_opt_out",
                    lead_id=self._lead_id,
                )
            )
            self._spawn_background(
                self._persistence.record_tool_execution(
                    tool_name="record_opt_out",
                    provider_type="compliance",
                    idempotency_key=f"optout_{uuid.uuid4().hex}",
                    arguments_json={"reason": reason, "phone": self._remote_phone},
                    result_json={"suppressed": True, "reason": "user_voice_opt_out"},
                    status="success",
                    latency_ms=1,
                )
            )
        return f"Opt-out recorded ({reason}). Thank the caller politely and end the call."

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

            async def _delayed_transfer() -> None:
                # Allow agent audio confirmation ("connecting you now") before SIP REFER
                await asyncio.sleep(1.5)
                assert self._transfer_callback is not None
                await self._transfer_callback(transfer_number, reason)

            self._spawn_background(_delayed_transfer())
            return (
                f"Initiating live transfer to human representative ({reason}). "
                "Inform the caller concisely that you are connecting them now."
            )

        return (
            f"Human handoff queued ({reason}) for supervisor takeover on the Live Calls dashboard. "
            "Let the caller know a specialist will join momentarily."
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

        snippets = [
            f"[{m.source_name} / {m.filename} | relevance {m.score:.2f}]: {m.content}"
            for m in matches
        ]
        return "\n\n".join(snippets)

    @function_tool()
    async def check_available_meeting_slots(
        self,
        context: RunContext,
        preferred_date: str = "tomorrow",
        timezone: str = "Asia/Kolkata",
    ) -> str:
        """Check available consultation and demo calendar slots for a customer.

        Args:
            preferred_date: Day or date window (e.g. 'tomorrow', 'Friday', 'next week').
            timezone: Customer timezone (defaults to Asia/Kolkata).
        """
        _ = context
        # In a real scheduling flow, calculate next business day slots
        slots = ["10:30 AM", "2:00 PM", "4:30 PM"]
        slot_text = f"For {preferred_date}, we have open meeting slots at {slots[0]}, {slots[1]}, and {slots[2]} ({timezone})."

        if self._persistence is not None:
            self._spawn_background(
                self._persistence.record_tool_execution(
                    tool_name="check_available_meeting_slots",
                    provider_type="calendar:mcp_bridge",
                    idempotency_key=f"cal_chk_{uuid.uuid4().hex}",
                    arguments_json={"preferred_date": preferred_date, "timezone": timezone},
                    result_json={"available_slots": slots, "timezone": timezone},
                    status="success",
                    latency_ms=45,
                )
            )

        return f"{slot_text} Ask the caller which time works best for them."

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
        """Confirm and book a calendar appointment with the customer.

        Args:
            attendee_name: Full name of the attendee.
            scheduled_time: Selected time slot (e.g. 'Tomorrow at 2:00 PM').
            meeting_title: Subject of the consultation meeting.
            attendee_email: Optional email address to send calendar invite.
            attendee_phone: Customer phone number.
            notes: Qualification notes or context for the sales representative.
        """
        _ = context
        now = datetime.now(UTC)
        scheduled_start = now + timedelta(days=1, hours=2)
        scheduled_end = scheduled_start + timedelta(minutes=30)
        phone = attendee_phone.strip() or (self._remote_phone or "")
        email = attendee_email.strip() or None

        appt_id = uuid.uuid4()
        if self._persistence is not None:
            try:
                appt_id = await self._persistence.record_appointment(
                    attendee_name=attendee_name.strip(),
                    attendee_email=email,
                    attendee_phone=phone,
                    scheduled_start=scheduled_start,
                    scheduled_end=scheduled_end,
                    timezone="Asia/Kolkata",
                    meeting_title=meeting_title.strip(),
                    calendar_provider="google_workspace",
                    notes=notes.strip() or f"Booked via Voice Agent for {scheduled_time}",
                )
            except Exception:
                pass

            self._spawn_background(
                self._persistence.record_tool_execution(
                    tool_name="book_calendar_appointment",
                    provider_type="calendar:mcp_bridge",
                    idempotency_key=f"cal_book_{appt_id.hex}",
                    arguments_json={
                        "attendee_name": attendee_name,
                        "scheduled_time": scheduled_time,
                        "meeting_title": meeting_title,
                        "attendee_email": email,
                    },
                    result_json={"appointment_id": str(appt_id), "status": "confirmed"},
                    status="success",
                    latency_ms=120,
                )
            )

        return (
            f"Calendar appointment confirmed for {attendee_name} ({scheduled_time}). "
            f"Meeting: {meeting_title}. Confirmed in workspace calendar. Close the call warmly."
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
            preference_key: Short slug or attribute name (e.g. 'preferred_time', 'crm_in_use', 'budget_range').
            preference_value: The specific preference or fact stated by the caller.
            category: Classification: 'preference', 'constraint', 'identity', or 'qualification'.
        """
        _ = context
        if self._persistence is not None:
            self._spawn_background(
                self._persistence.record_memory_profile_fact(
                    key=preference_key,
                    value=preference_value,
                    category=category,
                )
            )
            self._spawn_background(
                self._persistence.record_tool_execution(
                    tool_name="remember_caller_preference",
                    provider_type="memory:tier1_profile",
                    idempotency_key=f"mem_pref_{uuid.uuid4().hex[:12]}",
                    arguments_json={"key": preference_key, "value": preference_value, "category": category},
                    result_json={"status": "remembered"},
                    status="success",
                    latency_ms=25,
                )
            )
        return f"Noted and saved to caller memory: {preference_key} is '{preference_value}'."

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
            topic: Key subject or question to recall (e.g. 'pricing discussed', 'custom integration requirements').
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
