from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from livekit.agents import DEFAULT_API_CONNECT_OPTIONS, AgentSession, APIConnectOptions, llm
from livekit.agents.llm import ChatChunk, ChatContext, ChoiceDelta, FunctionToolCall, Tool
from livekit.agents.types import NOT_GIVEN, NotGivenOr

from app.sales.agent import SalesVoiceAgent

_MARKDOWN_OR_URL_RE = re.compile(r"(https?://|\*\*|__|```|^[-*]\s)", re.MULTILINE)


@dataclass
class ScriptedToolCall:
    """Deterministic tool invocation emitted by the eval LLM driver."""

    name: str
    arguments: dict[str, Any]
    call_id: str | None = None


@dataclass
class ScriptedModelStep:
    """One scripted LLM response (tool call(s) or spoken customer-facing text)."""

    content: str | None = None
    tool_calls: list[ScriptedToolCall] = field(default_factory=list)
    tool_output_assertion: Callable[[list[str]], None] | None = None


class _ScriptedEvalStream(llm.LLMStream):
    def __init__(
        self,
        llm_instance: ScriptedEvalLLM,
        *,
        step: ScriptedModelStep,
        chat_ctx: ChatContext,
        tools: list[Tool],
        conn_options: APIConnectOptions,
    ) -> None:
        super().__init__(
            llm_instance, chat_ctx=chat_ctx, tools=tools, conn_options=conn_options
        )
        self._step = step

    async def _run(self) -> None:
        if self._step.tool_output_assertion is not None:
            tool_outputs = [
                str(getattr(item, "output", ""))
                for item in self._chat_ctx.items
                if getattr(item, "type", "") == "function_call_output"
            ]
            self._step.tool_output_assertion(tool_outputs)

        calls = [
            FunctionToolCall(
                name=tc.name,
                arguments=json.dumps(tc.arguments),
                call_id=tc.call_id or f"call_{uuid.uuid4().hex[:12]}",
            )
            for tc in self._step.tool_calls
        ]
        self._event_ch.send_nowait(
            ChatChunk(
                id=f"chunk_{uuid.uuid4().hex[:10]}",
                delta=ChoiceDelta(
                    role="assistant",
                    content=self._step.content,
                    tool_calls=calls,
                ),
            )
        )


class ScriptedEvalLLM(llm.LLM):
    """Offline deterministic LLM for testing LiveKit AgentSession workflows & tools."""

    def __init__(self, steps: list[ScriptedModelStep]) -> None:
        super().__init__()
        self._steps = list(steps)

    @property
    def model(self) -> str:
        return "scripted-eval-llm"

    @property
    def provider(self) -> str:
        return "eval"

    def chat(
        self,
        *,
        chat_ctx: ChatContext,
        tools: list[Tool] | None = None,
        conn_options: APIConnectOptions = DEFAULT_API_CONNECT_OPTIONS,
        parallel_tool_calls: NotGivenOr[bool] = NOT_GIVEN,
        tool_choice: NotGivenOr[llm.ToolChoice] = NOT_GIVEN,
        extra_kwargs: NotGivenOr[dict[str, Any]] = NOT_GIVEN,
    ) -> llm.LLMStream:
        _ = (parallel_tool_calls, tool_choice, extra_kwargs)
        step = (
            self._steps.pop(0)
            if self._steps
            else ScriptedModelStep(content="Thank you for your time. Goodbye.")
        )
        return _ScriptedEvalStream(
            self,
            step=step,
            chat_ctx=chat_ctx,
            tools=list(tools or []),
            conn_options=conn_options,
        )


@dataclass
class SimulationTurn:
    user_input: str
    expected_substrings: list[str] = field(default_factory=list)


@dataclass
class ScenarioEvaluationResult:
    scenario_name: str
    language: str
    passed: bool
    turn_latencies_ms: list[int]
    assistant_replies: list[str]
    final_stage: str
    qualified: bool
    qualification_score: int
    opted_out: bool
    handoff_requested: bool
    voice_friendly: bool
    error: str | None = None


def is_voice_friendly_reply(text: str) -> bool:
    """Verify agent replies avoid markdown formatting, code fences, bullets, and raw URLs."""
    return bool(text.strip()) and not bool(_MARKDOWN_OR_URL_RE.search(text))


async def run_voice_scenario(
    *,
    scenario_name: str,
    language: str,
    agent: SalesVoiceAgent,
    steps: list[ScriptedModelStep],
    turns: list[SimulationTurn],
) -> ScenarioEvaluationResult:
    """Execute a multi-turn simulated voice conversation through LiveKit AgentSession."""
    eval_llm = ScriptedEvalLLM(steps)
    latencies: list[int] = []
    replies: list[str] = []
    voice_friendly = True

    try:
        async with AgentSession(llm=eval_llm) as session:
            await session.start(agent)
            for turn in turns:
                t0 = time.perf_counter()
                result = await session.run(user_input=turn.user_input)
                elapsed_ms = int((time.perf_counter() - t0) * 1000)
                latencies.append(elapsed_ms)

                # Extract final assistant text event from RunResult
                spoken_parts: list[str] = []
                for ev in result.events:
                    item = getattr(ev, "item", None)
                    if (
                        getattr(ev, "type", None) == "message"
                        and getattr(item, "role", None) == "assistant"
                    ):
                        txt = getattr(item, "text_content", None)
                        if txt:
                            spoken_parts.append(str(txt).strip())
                reply_text = " ".join(spoken_parts).strip()
                replies.append(reply_text)
                if not is_voice_friendly_reply(reply_text):
                    voice_friendly = False
                for expected in turn.expected_substrings:
                    assert expected.lower() in reply_text.lower(), (
                        f"Missing '{expected}' in reply: '{reply_text}'"
                    )

        # Drain any background DB persistence tasks spawned by @function_tool calls
        if agent._bg_tasks:
            await asyncio.gather(*list(agent._bg_tasks), return_exceptions=True)

        qualified, score = agent.sales_state.qualification_score()
        return ScenarioEvaluationResult(
            scenario_name=scenario_name,
            language=language,
            passed=voice_friendly,
            turn_latencies_ms=latencies,
            assistant_replies=replies,
            final_stage=agent.sales_state.current_stage.value,
            qualified=qualified,
            qualification_score=score,
            opted_out=agent.sales_state.opted_out,
            handoff_requested=agent.sales_state.handoff_requested,
            voice_friendly=voice_friendly,
        )
    except Exception as exc:
        qualified, score = agent.sales_state.qualification_score()
        return ScenarioEvaluationResult(
            scenario_name=scenario_name,
            language=language,
            passed=False,
            turn_latencies_ms=latencies,
            assistant_replies=replies,
            final_stage=agent.sales_state.current_stage.value,
            qualified=qualified,
            qualification_score=score,
            opted_out=agent.sales_state.opted_out,
            handoff_requested=agent.sales_state.handoff_requested,
            voice_friendly=False,
            error=str(exc),
        )
