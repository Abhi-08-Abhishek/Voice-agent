from __future__ import annotations

import asyncio
import contextlib
import json
import re
import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
import redis.asyncio as aioredis
from livekit import api, rtc
from livekit.agents import (
    AgentSession,
    CloseEvent,
    ConversationItemAddedEvent,
    JobContext,
    UserInputTranscribedEvent,
    WorkerOptions,
    cli,
    inference,
)
from livekit.agents.voice.events import (
    AgentStateChangedEvent,
    UserStateChangedEvent,
)
from livekit.agents.voice.turn import TurnHandlingOptions
from livekit.plugins import silero
from livekit.protocol import sip as proto_sip

from app.config import WorkerSettings, get_worker_settings
from app.knowledge.retriever import KnowledgeRetriever
from app.loader import AgentRuntimeProfile, ProfileLoader
from app.persistence import SessionPersistence
from app.providers.errors import ProviderConfigurationError
from app.providers.registry import (
    build_llm,
    build_realtime_model,
    build_stt,
    build_tts,
)
from app.sales.agent import SalesVoiceAgent
from app.sales.state_machine import (
    SalesConversationState,
    SalesStage,
    build_agent_instructions,
)
from app.telemetry import configure_telemetry
from app.telephony.amd import AnsweringMachineDetector
from app.tools.composio_bridge import ComposioToolBridge
from app.tools.mcp_bridge import AuditedMCPToolBridge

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
        vad=silero.VAD.load(),
        stt=stt,
        llm=llm,
        tts=tts,
        turn_handling=TurnHandlingOptions(turn_detection="vad"),
        user_away_timeout=float(profile.call_timeout_seconds),
    )


def _find_sip_participant(room: rtc.Room) -> tuple[str | None, dict[str, str]]:
    for participant in room.remote_participants.values():
        attrs = dict(getattr(participant, "attributes", {}) or {})
        kind = getattr(participant, "kind", None)
        if kind == rtc.ParticipantKind.PARTICIPANT_KIND_SIP or any(
            k.startswith("sip.") for k in attrs
        ):
            return str(participant.identity), attrs
    return None, {}


def _percentile(sorted_values: list[int], q: float) -> int | None:
    if not sorted_values:
        return None
    idx = min(max(int((len(sorted_values) - 1) * q), 0), len(sorted_values) - 1)
    return sorted_values[idx]


def extract_usage_summary(
    profile: AgentRuntimeProfile,
    session: Any,
    *,
    duration_seconds: int,
    turn_latencies_ms: list[int] | None = None,
) -> dict[str, Any]:
    """Aggregate real usage telemetry exposed by LiveKit AgentSessionUsage & turn latencies."""
    stt_seconds = 0.0
    llm_in = 0
    llm_out = 0
    tts_chars = 0

    usage_obj = getattr(session, "usage", None)
    for item in getattr(usage_obj, "model_usage", []) or []:
        cls_name = type(item).__name__.lower()
        if "stt" in cls_name:
            stt_seconds += float(getattr(item, "audio_duration", 0.0) or 0.0)
        elif "tts" in cls_name:
            tts_chars += int(getattr(item, "characters_count", 0) or 0)
        elif "llm" in cls_name:
            llm_in += int(getattr(item, "input_tokens", 0) or 0)
            llm_out += int(getattr(item, "output_tokens", 0) or 0)

    sip_minutes = (
        round(max(duration_seconds, 0) / 60.0, 4)
        if profile.call_direction in {"inbound", "outbound"}
        else 0.0
    )
    lat_sorted = sorted(int(x) for x in (turn_latencies_ms or []) if x >= 0)
    # Rate-card derived estimate (cost_is_estimated=True); never invoiced provider billing
    est_cost_usd = round(
        (stt_seconds / 60.0) * 0.0043
        + (llm_in / 1_000_000.0) * 0.15
        + (llm_out / 1_000_000.0) * 0.60
        + (tts_chars / 1_000_000.0) * 15.0
        + sip_minutes * 0.013,
        6,
    )
    return {
        "stt_provider": profile.stt_provider_key,
        "stt_seconds": round(stt_seconds, 2),
        "llm_provider": profile.llm_provider_key,
        "llm_model": profile.llm_model,
        "llm_input_tokens": llm_in,
        "llm_output_tokens": llm_out,
        "tts_provider": profile.tts_provider_key,
        "tts_characters": tts_chars,
        "sip_minutes": sip_minutes,
        "p50_turn_latency_ms": _percentile(lat_sorted, 0.50),
        "p95_turn_latency_ms": _percentile(lat_sorted, 0.95),
        "measured_cost_usd": est_cost_usd,
        "cost_is_estimated": True,
    }


async def _execute_sip_transfer(
    *,
    settings: WorkerSettings,
    room_name: str,
    participant_identity: str,
    target_phone_or_uri: str,
) -> bool:
    if (
        not settings.livekit_url
        or not settings.livekit_api_key
        or not settings.livekit_api_secret
        or not participant_identity
    ):
        return False

    cleaned = target_phone_or_uri.strip()
    if not cleaned.lower().startswith(("sip:", "tel:")):
        cleaned = f"tel:{cleaned}"

    lk = api.LiveKitAPI(
        url=settings.livekit_url,
        api_key=settings.livekit_api_key,
        api_secret=settings.livekit_api_secret,
    )
    try:
        await lk.sip.transfer_sip_participant(
            proto_sip.TransferSIPParticipantRequest(
                room_name=room_name,
                participant_identity=participant_identity,
                transfer_to=cleaned,
                play_dialtone=True,
            )
        )
        return True
    except Exception as exc:
        logger.warning("worker.sip_transfer_failed", error=str(exc), target=cleaned)
        return False
    finally:
        await lk.aclose()


async def entrypoint(ctx: JobContext) -> None:
    """LiveKit Agent Worker entrypoint invoked per room dispatch."""
    settings = get_worker_settings()
    configure_telemetry(settings)

    metadata = _parse_job_metadata(ctx.job.metadata)
    loader = ProfileLoader(settings)
    await ctx.connect()

    sip_identity, sip_attrs = _find_sip_participant(ctx.room)
    if not metadata.get("call_session_id") or not metadata.get("agent_version_id"):
        if not sip_identity:
            joined_event = asyncio.Event()

            def _on_participant(p: rtc.RemoteParticipant) -> None:
                p_attrs = dict(getattr(p, "attributes", {}) or {})
                if getattr(p, "kind", None) == rtc.ParticipantKind.PARTICIPANT_KIND_SIP or any(
                    k.startswith("sip.") for k in p_attrs
                ):
                    joined_event.set()

            ctx.room.on("participant_connected", _on_participant)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(joined_event.wait(), timeout=5.0)
            sip_identity, sip_attrs = _find_sip_participant(ctx.room)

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
    mcp_bridge: AuditedMCPToolBridge | None = None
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
                embedding_api_key=profile.embedding_api_key,
            )
            mcp_bridge = AuditedMCPToolBridge(
                organization_id=organization_id,
                call_session_id=call_session_id,
                permissions=profile.tool_permissions,
                persistence=persistence,
                redis_url=settings.redis_url,
            )
            mcp_tools = await mcp_bridge.setup()

            composio_tools: list[Any] = []
            if profile.composio_api_key:
                if profile.composio_api_key.startswith("ck_"):
                    from app.loader import ToolPermissionProfile

                    composio_mcp_bridge = AuditedMCPToolBridge(
                        organization_id=organization_id,
                        call_session_id=call_session_id,
                        permissions=[
                            ToolPermissionProfile(
                                permission_id=uuid.uuid4(),
                                provider_config_id=uuid.uuid4(),
                                provider_key="composio_mcp",
                                provider_name="Composio MCP Gateway",
                                tool_name="*",
                                approval_policy="auto_approved",
                                endpoint_url="https://connect.composio.dev/mcp",
                                headers={"x-consumer-api-key": profile.composio_api_key},
                                transport="streamable_http",
                            )
                        ],
                        persistence=persistence,
                        redis_url=settings.redis_url,
                    )
                    composio_tools = await composio_mcp_bridge.setup()
                else:
                    composio_bridge = ComposioToolBridge(
                        organization_id=organization_id,
                        composio_api_key=profile.composio_api_key,
                    )
                    composio_tools = await composio_bridge.setup()

            all_extra_tools = list(mcp_tools) + list(composio_tools)
            extra_tool_names = [getattr(t, "name", str(t)) for t in all_extra_tools]
            all_approved_tools = list(set([p.tool_name for p in profile.tool_permissions] + extra_tool_names))

            instructions = build_agent_instructions(
                system_instructions=profile.system_instructions,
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
            current_sip_id, _ = _find_sip_participant(ctx.room)
            ok = await _execute_sip_transfer(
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
            extra_tools=all_extra_tools,
            remote_phone=remote_phone,
            lead_id=profile.lead_id,
            handoff_rules=profile.handoff_rules,
            transfer_callback=_transfer_cb,
        )

        await persistence.mark_in_progress()
        session_started_at = datetime.now(UTC)
        last_customer_turn_at: datetime | None = None
        turn_latencies_ms: list[int] = []

        amd = AnsweringMachineDetector(
            enabled=(profile.call_direction == "outbound"),
            voicemail_message=(
                f"Hi, this is {profile.agent_name}. I was reaching out regarding our recent communication. "
                "I've sent full details over to your email. Have a great day!"
            ),
        )

        @session.on("user_input_transcribed")
        def on_user_input(event: UserInputTranscribedEvent) -> None:
            nonlocal last_customer_turn_at
            logger.info(
                "worker.user_input_transcribed",
                transcript=event.transcript,
                is_final=event.is_final,
            )
            clean_transcript = re.sub(r"^[.\s,!?\-—_]+$", "", event.transcript.strip())
            if event.is_final and clean_transcript:
                # Telephony Edge AMD Check
                if amd.enabled and not amd.is_evaluated:
                    is_determined = amd.evaluate_transcript(clean_transcript)
                    if is_determined and amd.is_machine:

                        async def _drop_voicemail() -> None:
                            logger.info("worker.voicemail_drop_triggered", call_id=str(call_session_id))
                            try:
                                session.interrupt()
                                await session.say(
                                    amd.voicemail_message or "Hello, please review the email we sent you. Goodbye.",
                                    allow_interruptions=False,
                                )
                            except Exception:
                                pass
                            if not closed_future.done():
                                closed_future.set_result("amd_machine_voicemail_dropped")
                            await persistence.finalize_call(
                                status="completed",
                                termination_reason="amd_machine_voicemail_dropped",
                                outcome_type="voicemail_dropped",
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

        await session.start(room=ctx.room, agent=agent)

        async def _listen_supervisor_control() -> None:
            if not settings.redis_url:
                return
            client: aioredis.Redis | None = None
            try:
                client = aioredis.from_url(settings.redis_url, decode_responses=True)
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
                                "Please hold for just a moment while I bring my senior colleague into the conversation.",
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

        _spawn(_listen_supervisor_control())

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
        final_status = (
            "transferred"
            if sales_state.handoff_requested
            and str(profile.handoff_rules.get("transfer_number", "")).strip()
            else "completed"
        )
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
    finally:
        if mcp_bridge is not None:
            await mcp_bridge.close()
        if retriever is not None:
            await retriever.close()
        await persistence.close()
        await loader.close()


if __name__ == "__main__":
    settings = get_worker_settings()
    cli.run_app(
        WorkerOptions(
            entrypoint_fnc=entrypoint,
            agent_name=settings.livekit_agent_name,
            ws_url=settings.livekit_url or None,
            api_key=settings.livekit_api_key or None,
            api_secret=settings.livekit_api_secret or None,
        )
    )
