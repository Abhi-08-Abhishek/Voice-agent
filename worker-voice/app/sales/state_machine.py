from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class SalesStage(StrEnum):
    INTRODUCTION = "INTRODUCTION"
    DISCOVERY = "DISCOVERY"
    QUALIFICATION = "QUALIFICATION"
    PRODUCT_DISCUSSION = "PRODUCT_DISCUSSION"
    OBJECTION_HANDLING = "OBJECTION_HANDLING"
    INTEREST_CONFIRMATION = "INTEREST_CONFIRMATION"
    APPOINTMENT = "APPOINTMENT"
    HUMAN_HANDOFF = "HUMAN_HANDOFF"
    CLOSING = "CLOSING"
    COMPLETED = "COMPLETED"


@dataclass
class SalesConversationState:
    """Tracks live stage progression, collected qualification fields, and opt-out status."""

    current_stage: SalesStage = SalesStage.INTRODUCTION
    workflow_stages: list[dict[str, Any]] = field(default_factory=list)
    qualification_schema: list[dict[str, Any]] = field(default_factory=list)
    collected_answers: dict[str, Any] = field(default_factory=dict)
    objections_raised: list[str] = field(default_factory=list)
    opted_out: bool = False
    handoff_requested: bool = False

    def transition_to(self, next_stage: SalesStage) -> SalesStage:
        self.current_stage = next_stage
        return self.current_stage

    def record_qualification_answer(self, key: str, value: Any) -> None:
        self.collected_answers[key] = value

    def remaining_qualification_questions(self) -> list[dict[str, Any]]:
        return [
            field
            for field in self.qualification_schema
            if field.get("key") not in self.collected_answers
        ]

    def qualification_score(self) -> tuple[bool, int]:
        required = [q for q in self.qualification_schema if q.get("required", True)]
        if not required:
            return bool(self.collected_answers), 100 if self.collected_answers else 0
        answered_req = sum(1 for q in required if q.get("key") in self.collected_answers)
        score = int((answered_req / len(required)) * 100)
        return answered_req == len(required), score


def build_agent_instructions(
    *,
    system_instructions: str,
    sales_objective: str,
    supported_languages: list[str],
    conversation_rules: list[str],
    workflow_stages: list[dict[str, Any]],
    qualification_schema: list[dict[str, Any]],
    language_override: str | None = None,
    knowledge_source_names: list[str] | None = None,
    approved_tool_names: list[str] | None = None,
    campaign_instructions: str | None = None,
    caller_memory_context: str | None = None,
) -> str:
    """Compile DB-driven agent config into concise, natural real-time voice instructions."""
    langs = language_override or ", ".join(supported_languages)
    rules_block = (
        "\n".join(f"- {r}" for r in conversation_rules)
        if conversation_rules
        else "- Keep replies concise (1-2 sentences) and conversational."
    )
    stages_block = (
        "\n".join(
            f"- {s.get('stage')}: {s.get('goal')}"
            for s in workflow_stages
        )
        if workflow_stages
        else "- INTRODUCTION -> DISCOVERY -> QUALIFICATION -> CLOSING"
    )
    qual_block = (
        "\n".join(
            f"- {q.get('key')} ({'required' if q.get('required', True) else 'optional'}): "
            f"{q.get('question')}"
            for q in qualification_schema
        )
        if qualification_schema
        else "- None configured"
    )

    return (
        f"{system_instructions.strip()}\n\n"
        f"Sales Objective: {sales_objective.strip()}\n"
        + (
            f"Campaign Context & Instructions: {campaign_instructions.strip()}\n\n"
            if campaign_instructions and campaign_instructions.strip()
            else ""
        )
        + (
            f"{caller_memory_context.strip()}\n\n"
            if caller_memory_context and caller_memory_context.strip()
            else ""
        )
        + f"Active Languages: {langs}. Mirror the caller's natural language "
        f"(English, Hindi, or Hinglish) smoothly.\n\n"
        f"Voice Conversation & Compliance Rules:\n"
        f"{rules_block}\n"
        f"- Clearly disclose in your opening turn that you are an AI sales assistant.\n"
        f"- Never sound scripted or repeat already answered questions.\n"
        f"- Speak naturally for phone/voice audio: avoid markdown, bullet symbols, or URLs.\n"
        f"- Natural Conversational Flow: Keep responses punchy (1-2 sentences). Use brief, natural acknowledgments (e.g. 'Sure, let me check...', 'Understood...', 'Got it...') when checking knowledge or calendar slots.\n"
        f"- Persistent Memory: If the caller states ongoing constraints, software tools they use, or specific preferences, call `remember_caller_preference`. If they ask about past conversations, call `recall_past_discussions`.\n"
        f"- Appointment Scheduling: When the caller expresses interest or agrees to a follow-up or demo, call `check_available_meeting_slots` to offer times, then call `book_calendar_appointment` once they pick a slot.\n"
        f"- If the caller asks not to be called again or presses 9, call `record_opt_out` "
        f"immediately and close politely.\n"
        f"- If the caller asks for a human representative, call `request_human_handoff`.\n\n"
        f"Sales Workflow Stages (call `advance_sales_stage` as the conversation progresses):\n"
        f"{stages_block}\n\n"
        f"Qualification Information to Gather Naturally "
        f"(call `save_qualification_answer` when answered):\n"
        f"{qual_block}"
        + (
            "\n\nAuthorized Company Knowledge Bases (ALWAYS call `search_knowledge_base` before "
            "answering product, pricing, SLA, or policy questions): "
            + ", ".join(knowledge_source_names)
            if knowledge_source_names
            else ""
        )
        + (
            "\n\nAuthorized External Tools / MCP Actions: "
            + ", ".join(approved_tool_names)
            + ". Strictly follow any verbal confirmation policy before executing write actions."
            if approved_tool_names
            else ""
        )
    )
