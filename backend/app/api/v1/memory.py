from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import Settings, get_settings
from app.db.models.identity import User
from app.db.session import get_db_session
from app.schemas.common import MessageResponse
from app.schemas.memory import (
    CallerMemoryOverviewOut,
    MemoryConsolidateRequest,
    MemoryConsolidateResponse,
    MemoryDealOut,
    MemoryDealUpdate,
    MemoryEpisodicOut,
    MemoryProfileCreate,
    MemoryProfileOut,
    MemorySemanticCreate,
    MemorySemanticOut,
    MemorySemanticSearchHit,
    MemorySemanticSearchRequest,
)
from app.services.memory_consolidation import MemoryConsolidationWorker
from app.services.memory_service import MemoryService

router = APIRouter(prefix="/memory", tags=["Caller & Lead Memory"])


@router.get("/overview", response_model=CallerMemoryOverviewOut)
async def get_caller_memory_overview(
    lead_id: uuid.UUID | None = Query(default=None),
    phone_e164: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> CallerMemoryOverviewOut:
    """Retrieve full 4-tier conversational memory snapshot and compiled prompt context."""
    if not lead_id and not phone_e164:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Either lead_id or phone_e164 must be provided",
        )

    service = MemoryService(session)
    profiles = await service.list_profile_facts(
        current_user.organization_id, lead_id=lead_id, phone_e164=phone_e164
    )
    deal_out = None
    if lead_id:
        deal = await service.get_or_create_deal(current_user.organization_id, lead_id)
        deal_out = MemoryDealOut.model_validate(deal)

    episodes = await service.list_episodes(
        current_user.organization_id, lead_id=lead_id, phone_e164=phone_e164, limit=5
    )
    semantics = await service.list_semantic_facts(
        current_user.organization_id, lead_id=lead_id, phone_e164=phone_e164
    )
    compiled = await service.build_caller_context(
        current_user.organization_id, lead_id=lead_id, phone_e164=phone_e164
    )

    return CallerMemoryOverviewOut(
        lead_id=lead_id,
        phone_e164=phone_e164,
        profiles=[MemoryProfileOut.model_validate(p) for p in profiles],
        deal=deal_out,
        recent_episodes=[MemoryEpisodicOut.model_validate(e) for e in episodes],
        semantic_count=len(semantics),
        compiled_prompt_context=compiled,
    )


# -----------------------------------------------------------------------------
# Tier 1: Profile Endpoints
# -----------------------------------------------------------------------------
@router.get("/profile", response_model=list[MemoryProfileOut])
async def list_profile_facts(
    lead_id: uuid.UUID | None = Query(default=None),
    phone_e164: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[MemoryProfileOut]:
    service = MemoryService(session)
    items = await service.list_profile_facts(
        current_user.organization_id, lead_id=lead_id, phone_e164=phone_e164
    )
    return [MemoryProfileOut.model_validate(item) for item in items]


@router.post("/profile", response_model=MemoryProfileOut, status_code=status.HTTP_201_CREATED)
async def set_profile_fact(
    payload: MemoryProfileCreate,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> MemoryProfileOut:
    service = MemoryService(session)
    item = await service.set_profile_fact(
        current_user.organization_id,
        payload.key,
        payload.value,
        category=payload.category,
        confidence=payload.confidence,
        lead_id=payload.lead_id,
        phone_e164=payload.phone_e164,
    )
    await session.commit()
    return MemoryProfileOut.model_validate(item)


@router.delete("/profile/{profile_id}", response_model=MessageResponse)
async def delete_profile_fact(
    profile_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    service = MemoryService(session)
    success = await service.delete_profile_fact(current_user.organization_id, profile_id)
    if not success:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Profile fact not found")
    await session.commit()
    return MessageResponse(message="Profile preference deleted successfully")


# -----------------------------------------------------------------------------
# Tier 2: Semantic Memory Endpoints
# -----------------------------------------------------------------------------
@router.get("/semantic", response_model=list[MemorySemanticOut])
async def list_semantic_facts(
    lead_id: uuid.UUID | None = Query(default=None),
    phone_e164: str | None = Query(default=None),
    category: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[MemorySemanticOut]:
    service = MemoryService(session)
    items = await service.list_semantic_facts(
        current_user.organization_id,
        lead_id=lead_id,
        phone_e164=phone_e164,
        category=category,
    )
    return [MemorySemanticOut.model_validate(item) for item in items]


@router.post("/semantic", response_model=MemorySemanticOut, status_code=status.HTTP_201_CREATED)
async def add_semantic_fact(
    payload: MemorySemanticCreate,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> MemorySemanticOut:
    service = MemoryService(session)
    item = await service.add_semantic_fact(
        current_user.organization_id,
        payload.content,
        category=payload.category,
        confidence=payload.confidence,
        lead_id=payload.lead_id,
        phone_e164=payload.phone_e164,
        source_call_session_id=payload.source_call_session_id,
    )
    await session.commit()
    return MemorySemanticOut.model_validate(item)


@router.post("/semantic/search", response_model=list[MemorySemanticSearchHit])
async def search_semantic_memory(
    payload: MemorySemanticSearchRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[MemorySemanticSearchHit]:
    service = MemoryService(session)
    hits = await service.search_semantic_memory(
        current_user.organization_id,
        payload.query,
        lead_id=payload.lead_id,
        phone_e164=payload.phone_e164,
        limit=payload.limit,
        category=payload.category,
    )
    return [MemorySemanticSearchHit.model_validate(h) for h in hits]


@router.delete("/semantic/{semantic_id}", response_model=MessageResponse)
async def delete_semantic_fact(
    semantic_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    service = MemoryService(session)
    success = await service.delete_semantic_fact(current_user.organization_id, semantic_id)
    if not success:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Semantic fact not found")
    await session.commit()
    return MessageResponse(message="Semantic knowledge item deleted successfully")


# -----------------------------------------------------------------------------
# Tier 3: Episodic Memory Endpoints
# -----------------------------------------------------------------------------
@router.get("/episodes", response_model=list[MemoryEpisodicOut])
async def list_episodes(
    lead_id: uuid.UUID | None = Query(default=None),
    phone_e164: str | None = Query(default=None),
    limit: int = Query(default=10, ge=1, le=50),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[MemoryEpisodicOut]:
    service = MemoryService(session)
    items = await service.list_episodes(
        current_user.organization_id, lead_id=lead_id, phone_e164=phone_e164, limit=limit
    )
    return [MemoryEpisodicOut.model_validate(item) for item in items]


# -----------------------------------------------------------------------------
# Tier 4: Deal Progress Endpoints
# -----------------------------------------------------------------------------
@router.get("/deal/{lead_id}", response_model=MemoryDealOut)
async def get_lead_deal(
    lead_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> MemoryDealOut:
    service = MemoryService(session)
    deal = await service.get_or_create_deal(current_user.organization_id, lead_id)
    return MemoryDealOut.model_validate(deal)


@router.put("/deal/{lead_id}", response_model=MemoryDealOut)
async def update_lead_deal(
    lead_id: uuid.UUID,
    payload: MemoryDealUpdate,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> MemoryDealOut:
    service = MemoryService(session)
    deal = await service.update_deal(
        current_user.organization_id,
        lead_id,
        deal_name=payload.deal_name,
        stage=payload.stage,
        goals=payload.goals,
        blockers=payload.blockers,
        competitors_mentioned=payload.competitors_mentioned,
    )
    await session.commit()
    return MemoryDealOut.model_validate(deal)


# -----------------------------------------------------------------------------
# Dreaming Consolidation Trigger
# -----------------------------------------------------------------------------
@router.post("/consolidate", response_model=MemoryConsolidateResponse)
async def consolidate_memory(
    payload: MemoryConsolidateRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> MemoryConsolidateResponse:
    """Analyze recent call episodes and consolidate durable facts into Tier 2 semantic memory."""
    worker = MemoryConsolidationWorker(session, settings)
    result = await worker.consolidate_caller_memory(
        current_user.organization_id, lead_id=payload.lead_id, phone_e164=payload.phone_e164
    )
    await session.commit()
    return MemoryConsolidateResponse(**result)
