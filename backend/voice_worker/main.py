from __future__ import annotations

import asyncio
import contextlib
import json
import re
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import redis.asyncio as aioredis
import structlog
from livekit import rtc
from livekit.agents import (
    AgentSession,
    APIConnectOptions,
    CloseEvent,
    ConversationItemAddedEvent,
    JobContext,
    StopResponse,
    UserInputTranscribedEvent,
    WorkerOptions,
    cli,
    llm,
    room_io,
)
from livekit.agents.voice.agent_session import SessionConnectOptions
from livekit.agents.voice.events import (
    AgentStateChangedEvent,
    UserStateChangedEvent,
)
from livekit.agents.voice.turn import TurnHandlingOptions
from livekit.plugins import silero

from agent_core.constants import SalesStage
from agent_core.guardrails import inspect_user_input, parse_guardrail_config
from agent_core.prompts import build_voice_instructions as build_agent_instructions
from agent_core.prompts import wrap_untrusted_data
from agent_core.workflow import SalesConversationState
from voice_worker.config import WorkerSettings, get_worker_settings
from voice_worker.knowledge.retriever import KnowledgeRetriever
from voice_worker.loader import AgentRuntimeProfile, ProfileLoader
from voice_worker.persistence import SessionPersistence
from voice_worker.providers.errors import ProviderConfigurationError
from voice_worker.providers.registry import (
    build_llm,
    build_realtime_model,
    build_stt,
    build_tts,
)
from voice_worker.sales.agent import SalesVoiceAgent
from voice_worker.telemetry import configure_telemetry, extract_usage_summary, flush_telemetry
from voice_worker.telephony.amd import AnsweringMachineDetector
from voice_worker.telephony.sip import (
    execute_sip_transfer,
    find_sip_participant,
    wait_for_sip_participant,
)
from voice_worker.tools.bridge import VoiceToolBridge

logger = structlog.get_logger(__name__)


def _parse_job_metadata(raw_metadata: str) -> dict[str, Any]:
    if not raw_metadata:
        return {}
    try:
        parsed = json.loads(raw_metadata)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


def _build_session_for_profile(profile: AgentRuntimeProfile, instructions: str) -> AgentSession:
    if profile.engine_mode == "realtime_multimodal":
        realtime = build_realtime_model(
            provider_key=profile.llm_provider_key,
            model=profile.llm_model,
            voice_id=profile.voice_id,
            temperature=profile.temperature,
            api_key=profile.llm_api_key,
            instructions=instructions,
            extra_config=profile.llm_config,
        )
        return AgentSession(
            llm=realtime,
            user_away_timeout=float(profile.call_timeout_seconds),
        )

    stt = build_stt(
        provider_key=profile.stt_provider_key,
        model=profile.stt_model,
        api_key=profile.stt_api_key,
        supported_languages=profile.supported_languages,
        language_override=profile.language_override,
        extra_config=profile.stt_config,
    )
    tts = build_tts(
        provider_key=profile.tts_provider_key,
        model=profile.tts_model,
        voice_id=profile.voice_id,
        speaking_speed=profile.speaking_speed,
        api_key=profile.tts_api_key,
        supported_languages=profile.supported_languages,
        language_override=profile.language_override,
        extra_config=profile.tts_config,
    )
    llm = build_llm(
        provider_key=profile.llm_provider_key,
        model=profile.llm_model,
        temperature=profile.temperature,
        api_key=profile.llm_api_key,
        extra_config=profile.llm_config,
    )

    return AgentSession(
        vad=silero.VAD.load(
            min_speech_duration=0.12,
            min_silence_duration=0.6,
            activation_threshold=0.58,
        ),
        stt=stt,
        llm=llm,
        tts=tts,
        turn_handling=TurnHandlingOptions(
            turn_detection="vad",
            interruption={
                "min_duration": 0.45,
                "min_words": 1,
                "false_interruption_timeout": 1.2,
                "resume_false_interruption": True,
            },
        ),
        conn_options=SessionConnectOptions(
            llm_conn_options=APIConnectOptions(
                max_retry=4,
                retry_interval=3.5,
                timeout=15.0,
            )
        ),
        user_away_timeout=float(profile.call_timeout_seconds),
    )


async def _listen_supervisor_control(
    *,
    settings: WorkerSettings,
    call_session_id: uuid.UUID,
    session: AgentSession,
    sales_state: SalesConversationState,
    persistence: SessionPersistence,
    closed_future: asyncio.Future[str],
) -> None:
    """Subscribe to Redis supervisor whisper and takeover commands for this call."""
    if not settings.redis_url:
        return
    client: aioredis.Redis | None = None
    try:
        client = aioredis.from_url(settings.redis_url, decode_responses=True, protocol=2)
        pubsub = client.pubsub()
        await pubsub.subscribe(f"call_control:{call_session_id}")
        async for msg in pubsub.listen():
            if msg.get("type") != "message":
                continue
            try:
                data = json.loads(str(msg.get("data", "{}")))
                action = data.get("action")
                if action == "whisper":
                    guidance = str(data.get("guidance", "")).strip()
                    if guidance:
                        logger.info(
                            "worker.supervisor_whisper_received",
                            call_id=str(call_session_id),
                            guidance=guidance,
                        )
                        await session.generate_reply(
                            instructions=(
                                f"[SUPERVISOR WHISPER GUIDANCE]: {guidance}. "
                                "Seamlessly adapt your next turn incorporating this advice."
                            )
                        )
                elif action == "takeover":
                    logger.info(
                        "worker.supervisor_takeover_received",
                        call_id=str(call_session_id),
                    )
                    sales_state.handoff_requested = True
                    sales_state.transition_to(SalesStage.CLOSING)
                    session.interrupt()
                    await session.say(
                        "Please hold for just a moment while I bring my senior colleague "
                        "into the conversation.",
                        allow_interruptions=False,
                    )
                    await persistence.mark_transferred(
                        target="human_supervisor",
                        reason="supervisor_takeover",
                    )
                    if not closed_future.done():
                        closed_future.set_result("supervisor_takeover")
                    break
            except Exception as inner_err:
                logger.warning("worker.supervisor_control_error", error=str(inner_err))
    except Exception as exc:
        logger.warning("worker.supervisor_pubsub_failed", error=str(exc))
    finally:
        if client is not None:
            await client.aclose()


async def entrypoint(ctx: JobContext) -> None:
    """LiveKit Agent Worker entrypoint invoked per room dispatch."""
    settings = get_worker_settings()
    from app.core.logging import configure_logging

    configure_logging(debug=settings.debug)
    configure_telemetry(settings)

    metadata = _parse_job_metadata(ctx.job.metadata)
    loader = ProfileLoader(settings)
    await ctx.connect()

    sip_identity, sip_attrs = find_sip_participant(ctx.room)
    if not metadata.get("call_session_id") or not metadata.get("agent_version_id"):
        if not sip_identity:
            sip_identity, sip_attrs = await wait_for_sip_participant(ctx.room, wait_seconds=5.0)

        resolved = await loader.resolve_inbound_sip_context(
            room_name=ctx.room.name,
            sip_trunk_id=sip_attrs.get("sip.trunkID"),
            called_number=sip_attrs.get("sip.trunkPhoneNumber"),
            caller_phone=sip_attrs.get("sip.phoneNumber"),
            sip_call_id=sip_attrs.get("sip.callID"),
            metadata=metadata,
        )
        if resolved is None:
            logger.error(
                "worker.missing_dispatch_or_inbound_context",
                metadata=metadata,
                sip_attrs=sip_attrs,
            )
            await loader.close()
            return
        call_session_id, organization_id, agent_version_id, language_override = resolved
    else:
        call_session_id = uuid.UUID(str(metadata["call_session_id"]))
        organization_id = uuid.UUID(str(metadata["organization_id"]))
        agent_version_id = uuid.UUID(str(metadata["agent_version_id"]))
        language_override = metadata.get("language_override")
        if not sip_identity and metadata.get("sip_participant_identity"):
            sip_identity = str(metadata["sip_participant_identity"])

    persistence = SessionPersistence(
        settings=settings,
        call_session_id=call_session_id,
        organization_id=organization_id,
    )
    bg_tasks: set[asyncio.Task[Any]] = set()

    def _spawn(coro: Any) -> None:
        task = asyncio.create_task(coro)
        bg_tasks.add(task)
        task.add_done_callback(bg_tasks.discard)

    retriever: KnowledgeRetriever | None = None
    tool_bridge: VoiceToolBridge | None = None
    session_started_at = datetime.now(UTC)
    try:
        try:
            profile = await loader.load_for_call_session(
                call_session_id=call_session_id,
                organization_id=organization_id,
                agent_version_id=agent_version_id,
                language_override=language_override,
            )
            retriever = KnowledgeRetriever(
                settings=settings,
                organization_id=organization_id,
                knowledge_links=profile.knowledge_links,
                agent_id=profile.agent_id,
                embedding_api_key=profile.embedding_api_key,
            )
            guardrail_cfg = parse_guardrail_config(profile.fallback_behavior)
            tool_bridge = VoiceToolBridge(persistence, guardrail_cfg)
            external_tools = await tool_bridge.setup(call_session_id)
            extra_tool_names = [
                str(getattr(getattr(t, "info", None), "name", None) or getattr(t, "name", str(t)))
                for t in external_tools
            ]
            all_approved_tools = extra_tool_names

            instructions = build_agent_instructions(
                system_instructions=profile.system_instructions,
                timezone_name=profile.timezone_name,
                sales_objective=profile.sales_objective,
                supported_languages=profile.supported_languages,
                conversation_rules=profile.conversation_rules,
                workflow_stages=profile.workflow_stages,
                qualification_schema=profile.qualification_schema,
                language_override=profile.language_override,
                knowledge_source_names=[k.knowledge_source_name for k in profile.knowledge_links],
                approved_tool_names=all_approved_tools,
                campaign_instructions=profile.campaign_instructions,
                caller_memory_context=profile.caller_memory_context,
                guardrail_cfg=guardrail_cfg,
            )
            prior_history = metadata.get("prior_chat_history") or []
            if prior_history:
                history_text = "\n".join(
                    f"{item['speaker']}: {item['text']}" for item in prior_history[-14:]
                )
                instructions += (
                    "\nThe caller just switched from chat.\n"
                    + wrap_untrusted_data("prior_chat", history_text, guardrail_cfg)
                    + "\nContinue the conversation without repeating answered questions."
                )
            session = _build_session_for_profile(profile, instructions)
        except (ProviderConfigurationError, Exception) as exc:
            logger.error(
                "worker.provider_config_error", error=str(exc), call_id=str(call_session_id)
            )
            await persistence.finalize_call(
                status="failed",
                termination_reason=f"provider_error: {exc}",
                outcome_type="failed",
            )
            return

        sales_state = SalesConversationState(
            workflow_stages=profile.workflow_stages,
            qualification_schema=profile.qualification_schema,
        )

        async def _transfer_cb(target: str, reason: str) -> bool:
            current_sip_id, _ = find_sip_participant(ctx.room)
            ok = await execute_sip_transfer(
                settings=settings,
                room_name=ctx.room.name,
                participant_identity=current_sip_id or sip_identity or "",
                target_phone_or_uri=target,
            )
            if ok:
                await persistence.mark_transferred(target=target, reason=reason)
            return ok

        remote_phone = profile.remote_phone or sip_attrs.get("sip.phoneNumber")
        agent = SalesVoiceAgent(
            instructions=instructions,
            sales_state=sales_state,
            persistence=persistence,
            retriever=retriever,
            extra_tools=external_tools,
            remote_phone=remote_phone,
            lead_id=profile.lead_id,
            handoff_rules=profile.handoff_rules,
            transfer_callback=_transfer_cb,
            guardrail_cfg=guardrail_cfg,
            system_instructions=profile.system_instructions,
            sales_objective=profile.sales_objective,
            llm_provider_key=profile.llm_provider_key,
            llm_api_key=profile.llm_api_key,
            llm_model=profile.llm_model,
            agent_version_id=profile.agent_version_id,
            timezone_name=profile.timezone_name,
            confirm_tool_action=tool_bridge.confirm,
        )

        await persistence.mark_in_progress()
        session_started_at = datetime.now(UTC)
        last_customer_turn_at: datetime | None = None
        turn_latencies_ms: list[int] = []

        amd = AnsweringMachineDetector(
            enabled=(profile.call_direction == "outbound"),
            voicemail_message=profile.fallback_behavior.get("voicemail_message"),
        )

        @session.on("user_input_transcribed")
        def on_user_input(event: UserInputTranscribedEvent) -> None:
            nonlocal last_customer_turn_at
            logger.info(
                "worker.user_input_transcribed",
                is_final=event.is_final,
            )
            clean_transcript = re.sub(r"^[.\s,!?\-—_]+$", "", event.transcript.strip())
            if event.is_final and clean_transcript:
                # Telephony Edge AMD Check
                if amd.enabled and not amd.is_evaluated:
                    is_determined = amd.evaluate_transcript(clean_transcript)
                    if is_determined and amd.is_machine:

                        async def _drop_voicemail() -> None:
                            logger.info(
                                "worker.voicemail_drop_triggered", call_id=str(call_session_id)
                            )
                            try:
                                session.interrupt()
                                if amd.voicemail_message:
                                    await session.say(
                                        amd.voicemail_message, allow_interruptions=False
                                    )
                            except Exception:
                                pass
                            if not closed_future.done():
                                closed_future.set_result(
                                    "amd_machine_voicemail_dropped"
                                    if amd.voicemail_message
                                    else "amd_machine_detected"
                                )
                            await session.aclose()

                        _spawn(_drop_voicemail())
                        return
                    elif is_determined:
                        amd.mark_human()

                last_customer_turn_at = datetime.now(UTC)
                _spawn(
                    persistence.append_transcript(
                        speaker="customer",
                        text_content=clean_transcript,
                        is_final=True,
                    )
                )
                if profile.engine_mode == "realtime_multimodal":

                    async def _check_realtime_input(txt: str = clean_transcript) -> None:
                        started = time.perf_counter()
                        dec = await inspect_user_input(
                            txt,
                            guardrail_cfg,
                            provider_key=profile.llm_provider_key,
                            api_key=profile.llm_api_key,
                            model=profile.llm_model,
                        )
                        if not dec.allowed:
                            await persistence.record_tool_execution(
                                tool_name="input_guardrail",
                                provider_type="guardrail",
                                idempotency_key=f"guard_rt_{uuid.uuid4().hex}",
                                arguments_json={"sample": txt[:200]},
                                result_json={"category": dec.category, "reason": dec.reason},
                                status="blocked",
                                latency_ms=int((time.perf_counter() - started) * 1000),
                            )
                            with contextlib.suppress(Exception):
                                session.interrupt()
                                session.say(dec.safe_reply, allow_interruptions=True)

                    _spawn(_check_realtime_input())

        @session.on("user_state_changed")
        def on_user_state_changed(event: UserStateChangedEvent) -> None:
            logger.info(
                "worker.user_state_changed",
                old_state=event.old_state,
                new_state=event.new_state,
            )

        @session.on("agent_state_changed")
        def on_agent_state_changed(event: AgentStateChangedEvent) -> None:
            logger.info(
                "worker.agent_state_changed",
                old_state=event.old_state,
                new_state=event.new_state,
            )

        @session.on("error")
        def on_session_error(event: Any) -> None:
            logger.error(
                "worker.session_error",
                error=str(getattr(event, "error", event)),
                event_type=getattr(event, "type", "error"),
            )

        @session.on("conversation_item_added")
        def on_item_added(event: ConversationItemAddedEvent) -> None:
            nonlocal last_customer_turn_at
            item = event.item
            role = getattr(item, "role", None)
            if role == "assistant":
                if last_customer_turn_at is not None:
                    elapsed_ms = int(
                        (datetime.now(UTC) - last_customer_turn_at).total_seconds() * 1000
                    )
                    if 0 <= elapsed_ms <= 60_000:
                        turn_latencies_ms.append(elapsed_ms)
                    last_customer_turn_at = None
                text_content = getattr(item, "text_content", "") or ""
                interrupted = bool(getattr(item, "interrupted", False))
                if text_content.strip():
                    _spawn(
                        persistence.append_transcript(
                            speaker="agent",
                            text_content=text_content,
                            is_final=True,
                            was_interrupted=interrupted,
                        )
                    )

        closed_future: asyncio.Future[str] = asyncio.get_running_loop().create_future()

        @session.on("close")
        def on_close(event: CloseEvent) -> None:
            reason = getattr(event, "reason", "session_closed")
            if not closed_future.done():
                closed_future.set_result(str(reason))

        @ctx.room.on("sip_dtmf_received")
        def on_sip_dtmf(dtmf: rtc.SipDTMF) -> None:
            digit = str(getattr(dtmf, "digit", "")).strip()
            code = getattr(dtmf, "code", None)
            if digit == "9" or code == 9:

                async def _handle_dtmf_opt_out() -> None:
                    if sales_state.opted_out:
                        return
                    sales_state.opted_out = True
                    sales_state.transition_to(SalesStage.CLOSING)
                    await persistence.append_transcript(
                        speaker="customer",
                        text_content="[DTMF 9 Opt-Out Pressed]",
                        is_final=True,
                    )
                    await persistence.record_opt_out(
                        phone_e164=remote_phone,
                        reason="dtmf_opt_out",
                        lead_id=profile.lead_id,
                    )
                    try:
                        session.interrupt()
                        await session.say(
                            "Understood. Your number has been removed from our calling list "
                            "immediately. Goodbye.",
                            allow_interruptions=False,
                        )
                    except Exception:
                        pass
                    if not closed_future.done():
                        closed_future.set_result("dtmf_opt_out")
                    await session.aclose()

                _spawn(_handle_dtmf_opt_out())

        async def _process_text_turn(sess: AgentSession, raw_text: str) -> None:
            nonlocal last_customer_turn_at
            clean_text = (raw_text or "").strip()
            if not clean_text:
                return
            last_customer_turn_at = datetime.now(UTC)
            _spawn(
                persistence.append_transcript(
                    speaker="customer",
                    text_content=clean_text,
                    is_final=True,
                )
            )
            try:
                await agent.on_user_turn_completed(
                    agent.chat_ctx,
                    llm.ChatMessage(role="user", content=[clean_text]),
                )
            except StopResponse:
                return
            async with sess._claim_user_turn():
                await sess.interrupt()
                sess.generate_reply(user_input=clean_text)

        async def _on_text_input(sess: AgentSession, ev: room_io.TextInputEvent) -> None:
            await _process_text_turn(sess, ev.text)

        await session.start(
            room=ctx.room,
            agent=agent,
            room_options=room_io.RoomOptions(
                text_input=room_io.TextInputOptions(text_input_cb=_on_text_input)
            ),
        )

        _spawn(
            _listen_supervisor_control(
                settings=settings,
                call_session_id=call_session_id,
                session=session,
                sales_state=sales_state,
                persistence=persistence,
                closed_future=closed_future,
            )
        )

        initial_message = str(metadata.get("initial_message") or "").strip()
        if initial_message:
            await _process_text_turn(session, initial_message)
        else:
            await session.generate_reply(
                instructions=f"Deliver this greeting naturally: {profile.greeting_message}"
            )

        try:
            termination_reason = await asyncio.wait_for(
                closed_future, timeout=float(profile.max_duration_seconds)
            )
        except TimeoutError:
            termination_reason = "max_duration_reached"
            await session.aclose()

        if bg_tasks:
            await asyncio.gather(*bg_tasks, return_exceptions=True)

        duration_seconds = max(int((datetime.now(UTC) - session_started_at).total_seconds()), 0)
        is_qualified, score = sales_state.qualification_score()
        outcome_type = (
            "opted_out"
            if sales_state.opted_out
            else ("handoff_requested" if sales_state.handoff_requested else "completed")
        )
        final_status = "transferred" if sales_state.handoff_confirmed else "completed"
        await persistence.finalize_call(
            status=final_status,
            termination_reason=termination_reason,
            is_qualified=is_qualified,
            qualification_score=score,
            qualification_answers=sales_state.collected_answers,
            outcome_type=outcome_type,
            objections=sales_state.objections_raised,
            usage_summary=extract_usage_summary(
                profile,
                session,
                duration_seconds=duration_seconds,
                turn_latencies_ms=turn_latencies_ms,
            ),
        )
        from app.core.config import get_settings
        from app.services.memory_consolidation import schedule_call_consolidation
        from app.services.qa_service import schedule_call_qa_evaluation

        app_settings = get_settings()
        await schedule_call_consolidation(organization_id, call_session_id, app_settings)
        await schedule_call_qa_evaluation(organization_id, call_session_id, app_settings)

    finally:
        if tool_bridge is not None:
            await tool_bridge.close()
        if retriever is not None:
            await retriever.close()
        await persistence.close()
        await loader.close()
        flush_telemetry()


if __name__ == "__main__":
    settings = get_worker_settings()
    cli.run_app(
        WorkerOptions(
            entrypoint_fnc=entrypoint,
            agent_name=settings.livekit_agent_name,
            ws_url=settings.livekit_internal_url or settings.livekit_url,
            api_key=settings.livekit_api_key or None,
            api_secret=settings.livekit_api_secret or None,
        )
    )
