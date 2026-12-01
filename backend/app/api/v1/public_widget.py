from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, status
from livekit import api
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.config import Settings, get_settings
from app.core.exceptions import ValidationDomainError
from app.db.models.agent import Agent
from app.db.models.call import CallSession, ToolExecution
from app.db.models.identity import Organization
from app.db.session import get_db_session
from app.repositories.call_repo import CallRepository
from app.schemas.agent import AgentWidgetConfig
from app.schemas.call import ChatCardOut, ToolExecutionTraceOut
from app.services.agent_chat_service import AgentChatService
from app.services.memory_consolidation import schedule_call_consolidation
from app.services.qa_service import schedule_call_qa_evaluation
from app.services.telephony_service import LiveKitSDKGateway
from app.services.widget_service import (
    create_visitor_token,
    enforce_widget_limits,
    get_visitor_call,
    reserve_widget_voice_capacity,
    visitor_identity,
)

router = APIRouter(prefix="/public/widget", tags=["Public Website Widget"])


class PublicVisitorInfo(BaseModel):
    name: str | None = Field(default=None, max_length=160)
    phone_e164: str | None = Field(default=None, pattern=r"^\+[1-9]\d{7,14}$")
    email: EmailStr | None = None


class PublicWidgetConfigOut(BaseModel):
    agent_name: str
    greeting_message: str
    supported_languages: list[str]
    config: AgentWidgetConfig


class PublicWidgetChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    call_session_id: uuid.UUID | None = None
    visitor: PublicVisitorInfo | None = None


class PublicWidgetChatOut(BaseModel):
    call_session_id: uuid.UUID
    reply: str
    cards: list[ChatCardOut] = Field(default_factory=list)
    tools_used: list[ToolExecutionTraceOut] = Field(default_factory=list)
    latency_ms: int


class PublicWidgetVoiceRequest(BaseModel):
    participant_name: str = Field(default="Website Visitor", min_length=1, max_length=100)
    language_override: str | None = Field(default=None, max_length=32)
    visitor: PublicVisitorInfo | None = None
    prior_chat_session_id: uuid.UUID | None = None


class PublicWidgetVoiceOut(BaseModel):
    call_session_id: uuid.UUID
    room_name: str
    livekit_url: str
    participant_token: str
    agent_name: str


async def _load_enabled_widget_agent(
    session: AsyncSession, widget_key: str, request: Request
) -> tuple[Agent, AgentWidgetConfig]:
    stmt = (
        select(Agent)
        .join(Organization, Organization.id == Agent.organization_id)
        .options(joinedload(Agent.active_version))
        .where(
            Agent.widget_key == widget_key,
            Agent.widget_enabled.is_(True),
            Agent.deleted_at.is_(None),
            Organization.is_active.is_(True),
        )
    )
    agent = (await session.execute(stmt)).scalar_one_or_none()
    if not agent or not agent.active_version:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Website widget is disabled or not found.",
        )

    cfg = AgentWidgetConfig.model_validate(agent.widget_config_json or {})

    return agent, cfg


def _record_visitor_contact(
    session: AsyncSession, agent: Agent, call_id: uuid.UUID, visitor: PublicVisitorInfo | None
) -> None:
    if visitor and any(visitor.model_dump(exclude_none=True).values()):
        session.add(
            ToolExecution(
                organization_id=agent.organization_id,
                call_session_id=call_id,
                tool_name="visitor_contact",
                provider_type="internal",
                idempotency_key=f"visitor-contact-{call_id}",
                arguments_json=visitor.model_dump(exclude_none=True),
                result_json={"identity_verified": False},
                status="received",
                latency_ms=0,
            )
        )


@router.post("/{widget_key}/session")
async def create_public_widget_session(
    widget_key: str,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    agent, _ = await _load_enabled_widget_agent(session, widget_key, request)
    await enforce_widget_limits(request, agent, settings)
    return {"token": create_visitor_token(agent, settings)}


@router.get("/{widget_key}/config", response_model=PublicWidgetConfigOut)
async def get_public_widget_config(
    widget_key: str,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
) -> PublicWidgetConfigOut:
    """Return safe public metadata and branding configuration for an embedded widget."""
    agent, cfg = await _load_enabled_widget_agent(session, widget_key, request)
    version = agent.active_version
    assert version is not None
    return PublicWidgetConfigOut(
        agent_name=cfg.title or agent.name,
        greeting_message=version.greeting_message,
        supported_languages=list(version.supported_languages or ["en"]),
        config=cfg,
    )


@router.post("/{widget_key}/chat", response_model=PublicWidgetChatOut)
async def run_public_widget_chat(
    widget_key: str,
    payload: PublicWidgetChatRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> PublicWidgetChatOut:
    """Handle one website visitor text chat turn using shared KB + Neo4j + Memory."""
    agent, cfg = await _load_enabled_widget_agent(session, widget_key, request)
    if cfg.mode == "voice":
        raise ValidationDomainError("This widget is configured for Voice mode only.")

    visitor_id = visitor_identity(request, agent, settings)
    await enforce_widget_limits(request, agent, settings)
    if payload.call_session_id:
        call = await get_visitor_call(
            session, agent, visitor_id, payload.call_session_id, "web_chat"
        )
        if call.status != "in_progress":
            raise ValidationDomainError("This conversation has ended. Start a new session.")
    else:
        call_id = uuid.uuid4()
        call = CallSession(
            id=call_id,
            organization_id=agent.organization_id,
            agent_id=agent.id,
            agent_version_id=agent.active_version.id,
            direction="web_chat",
            livekit_room_name=f"widget-{visitor_id.hex}-chat-{call_id.hex}",
            status="in_progress",
            current_stage="INTRODUCTION",
        )
        session.add(call)
        await session.flush()
        _record_visitor_contact(session, agent, call.id, payload.visitor)

    chat_service = AgentChatService(session, settings)
    result = await chat_service.run_turn(
        organization_id=agent.organization_id,
        agent_id=agent.id,
        message=payload.message,
        direction="web_chat",
        call_session_id=call.id,
    )
    return PublicWidgetChatOut(
        call_session_id=result.call_session_id,
        reply=result.reply,
        cards=[
            ChatCardOut(
                entity_key=c.entity_key,
                title=c.title,
                subtitle=c.subtitle,
                entity_type=c.entity_type,
                price=c.price,
                currency=c.currency,
                in_stock=c.in_stock,
                action_url=c.action_url,
                relations=c.relations,
            )
            for c in result.cards
        ],
        tools_used=[
            ToolExecutionTraceOut(
                tool_name=t.tool_name,
                provider_type=t.provider_type,
                status=t.status,
                latency_ms=t.latency_ms,
            )
            for t in result.tools_used
        ],
        latency_ms=result.latency_ms,
    )


@router.post("/{widget_key}/voice-session", response_model=PublicWidgetVoiceOut)
async def create_public_widget_voice_session(
    widget_key: str,
    payload: PublicWidgetVoiceRequest,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> PublicWidgetVoiceOut:
    """Create a public website WebRTC voice session via LiveKit."""
    agent, cfg = await _load_enabled_widget_agent(session, widget_key, request)
    if cfg.mode == "chat":
        raise ValidationDomainError("This widget is configured for Text Chat mode only.")

    if not settings.livekit_url or not settings.livekit_api_key or not settings.livekit_api_secret:
        raise ValidationDomainError(
            "LiveKit credentials are not configured on the platform server for live voice."
        )

    visitor_id = visitor_identity(request, agent, settings)
    await enforce_widget_limits(request, agent, settings)
    prior = None
    history = []
    if payload.prior_chat_session_id:
        prior = await get_visitor_call(
            session, agent, visitor_id, payload.prior_chat_session_id, "web_chat"
        )
        segments = await CallRepository(session).list_transcripts(agent.organization_id, prior.id)
        history = [{"speaker": item.speaker, "text": item.text[:2000]} for item in segments[-14:]]
    await reserve_widget_voice_capacity(session, agent, settings)

    call_repo = CallRepository(session)
    version = agent.active_version
    assert version is not None

    call_id = uuid.uuid4()
    room_name = f"widget-{visitor_id.hex}-voice-{call_id.hex}"
    call_session = CallSession(
        id=call_id,
        organization_id=agent.organization_id,
        agent_id=agent.id,
        agent_version_id=version.id,
        direction="web_voice",
        livekit_room_name=room_name,
        language_detected=payload.language_override,
        current_stage="INTRODUCTION",
        status="initiated",
    )
    call_repo.add_call_session(call_session)
    await session.flush()
    _record_visitor_contact(session, agent, call_id, payload.visitor)

    dispatch_metadata = json.dumps(
        {
            "call_session_id": str(call_id),
            "organization_id": str(agent.organization_id),
            "agent_id": str(agent.id),
            "agent_version_id": str(version.id),
            "language_override": payload.language_override,
            "direction": "web_voice",
            "prior_chat_history": history,
            "prior_chat_session_id": str(payload.prior_chat_session_id)
            if payload.prior_chat_session_id
            else None,
        }
    )

    token = (
        api.AccessToken(
            api_key=settings.livekit_api_key,
            api_secret=settings.livekit_api_secret,
        )
        .with_ttl(timedelta(minutes=settings.widget_session_minutes))
        .with_identity(f"visitor-{visitor_id.hex}")
        .with_name(payload.participant_name.strip())
        .with_grants(
            api.VideoGrants(
                room_join=True,
                room=room_name,
                can_publish=True,
                can_subscribe=True,
            )
        )
        .with_room_config(
            api.RoomConfiguration(
                agents=[
                    api.RoomAgentDispatch(
                        agent_name=settings.livekit_agent_name,
                        metadata=dispatch_metadata,
                    )
                ]
            )
        )
        .to_jwt()
    )

    await session.commit()
    if prior and prior.status == "in_progress":
        prior.status = "completed"
        prior.ended_at = datetime.now(UTC)
        await session.commit()
        await schedule_call_qa_evaluation(agent.organization_id, prior.id, settings)

    return PublicWidgetVoiceOut(
        call_session_id=call_id,
        room_name=room_name,
        livekit_url=settings.livekit_url,
        participant_token=token,
        agent_name=cfg.title or agent.name,
    )


@router.post("/{widget_key}/chat/{call_session_id}/end", status_code=status.HTTP_202_ACCEPTED)
async def end_public_widget_chat(
    widget_key: str,
    call_session_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    """Finalize a website chat session and queue 4-tier LLM memory consolidation."""
    agent, _ = await _load_enabled_widget_agent(session, widget_key, request)
    visitor_id = visitor_identity(request, agent, settings)
    call = await get_visitor_call(session, agent, visitor_id, call_session_id, "web_chat")
    if call.status == "in_progress":
        call.status = "completed"
        call.ended_at = datetime.now(UTC)
        await session.commit()
        await schedule_call_consolidation(agent.organization_id, call.id, settings)
        await schedule_call_qa_evaluation(agent.organization_id, call.id, settings)
    return {"status": call.status}


@router.post("/{widget_key}/voice/{call_session_id}/end")
async def end_public_widget_voice(
    widget_key: str,
    call_session_id: uuid.UUID,
    request: Request,
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    agent, _ = await _load_enabled_widget_agent(session, widget_key, request)
    visitor_id = visitor_identity(request, agent, settings)
    call = await get_visitor_call(session, agent, visitor_id, call_session_id, "web_voice")
    if call.status in {"initiated", "ringing", "in_progress"}:
        await LiveKitSDKGateway(settings).delete_room(call.livekit_room_name)
        call.status = "completed"
        call.ended_at = datetime.now(UTC)
        await session.commit()
        await schedule_call_qa_evaluation(agent.organization_id, call.id, settings)
    return {"status": call.status}
