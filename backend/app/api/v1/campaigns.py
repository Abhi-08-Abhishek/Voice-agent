from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_livekit_gateway, require_roles
from app.core.config import Settings, get_settings
from app.db.models.identity import User
from app.db.session import get_db_session
from app.schemas.campaign import (
    CampaignCreate,
    CampaignDetailOut,
    CampaignDispatchBatchRequest,
    CampaignEnrollLeadsRequest,
    CampaignEnrollResultOut,
    CampaignLeadOut,
    CampaignOut,
    CampaignTickResultOut,
    CampaignUpdate,
)
from app.schemas.common import PaginatedResponse, PaginationMeta
from app.services.campaign_service import CampaignService
from app.services.telephony_service import LiveKitGateway

router = APIRouter(prefix="/campaigns", tags=["Campaigns"])


@router.get("", response_model=PaginatedResponse[CampaignOut])
async def list_campaigns(
    status_filter: str | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    gateway: LiveKitGateway = Depends(get_livekit_gateway),
) -> PaginatedResponse[CampaignOut]:
    """List outbound campaigns with per-campaign lead state summaries."""
    service = CampaignService(session, settings, gateway)
    items, total, total_pages = await service.list_campaigns(
        current_user.organization_id, status=status_filter, page=page, page_size=page_size
    )
    return PaginatedResponse(
        items=items,
        meta=PaginationMeta(
            page=page, page_size=page_size, total=total, total_pages=total_pages
        ),
    )


@router.post("", response_model=CampaignDetailOut, status_code=status.HTTP_201_CREATED)
async def create_campaign(
    payload: CampaignCreate,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    gateway: LiveKitGateway = Depends(get_livekit_gateway),
) -> CampaignDetailOut:
    """Create an outbound campaign and optionally enroll an initial set of leads."""
    service = CampaignService(session, settings, gateway)
    return await service.create_campaign(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        payload=payload,
    )


@router.get("/{campaign_id}", response_model=CampaignDetailOut)
async def get_campaign(
    campaign_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    gateway: LiveKitGateway = Depends(get_livekit_gateway),
) -> CampaignDetailOut:
    service = CampaignService(session, settings, gateway)
    return await service.get_campaign_detail(current_user.organization_id, campaign_id)


@router.patch("/{campaign_id}", response_model=CampaignDetailOut)
async def update_campaign(
    campaign_id: uuid.UUID,
    payload: CampaignUpdate,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    gateway: LiveKitGateway = Depends(get_livekit_gateway),
) -> CampaignDetailOut:
    service = CampaignService(session, settings, gateway)
    return await service.update_campaign(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        campaign_id=campaign_id,
        payload=payload,
    )


@router.post("/{campaign_id}/leads", response_model=CampaignEnrollResultOut)
async def enroll_campaign_leads(
    campaign_id: uuid.UUID,
    payload: CampaignEnrollLeadsRequest,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    gateway: LiveKitGateway = Depends(get_livekit_gateway),
) -> CampaignEnrollResultOut:
    """Enroll leads into a campaign (explicit IDs or filtered tenant leads)."""
    service = CampaignService(session, settings, gateway)
    return await service.enroll_leads(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        campaign_id=campaign_id,
        payload=payload,
    )


@router.get("/{campaign_id}/leads", response_model=PaginatedResponse[CampaignLeadOut])
async def list_campaign_leads(
    campaign_id: uuid.UUID,
    state: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    gateway: LiveKitGateway = Depends(get_livekit_gateway),
) -> PaginatedResponse[CampaignLeadOut]:
    service = CampaignService(session, settings, gateway)
    items, total, total_pages = await service.list_campaign_leads(
        current_user.organization_id,
        campaign_id,
        state=state,
        page=page,
        page_size=page_size,
    )
    return PaginatedResponse(
        items=items,
        meta=PaginationMeta(
            page=page, page_size=page_size, total=total, total_pages=total_pages
        ),
    )


@router.post("/{campaign_id}/start", response_model=CampaignDetailOut)
async def start_campaign(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    gateway: LiveKitGateway = Depends(get_livekit_gateway),
) -> CampaignDetailOut:
    service = CampaignService(session, settings, gateway)
    return await service.start_campaign(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        campaign_id=campaign_id,
    )


@router.post("/{campaign_id}/pause", response_model=CampaignDetailOut)
async def pause_campaign(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    gateway: LiveKitGateway = Depends(get_livekit_gateway),
) -> CampaignDetailOut:
    service = CampaignService(session, settings, gateway)
    return await service.pause_campaign(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        campaign_id=campaign_id,
    )


@router.post("/{campaign_id}/resume", response_model=CampaignDetailOut)
async def resume_campaign(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    gateway: LiveKitGateway = Depends(get_livekit_gateway),
) -> CampaignDetailOut:
    service = CampaignService(session, settings, gateway)
    return await service.resume_campaign(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        campaign_id=campaign_id,
    )


@router.post("/{campaign_id}/cancel", response_model=CampaignDetailOut)
async def cancel_campaign(
    campaign_id: uuid.UUID,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    gateway: LiveKitGateway = Depends(get_livekit_gateway),
) -> CampaignDetailOut:
    service = CampaignService(session, settings, gateway)
    return await service.cancel_campaign(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        campaign_id=campaign_id,
    )


@router.post("/{campaign_id}/dispatch-batch", response_model=CampaignTickResultOut)
async def dispatch_campaign_batch(
    campaign_id: uuid.UUID,
    payload: CampaignDispatchBatchRequest = CampaignDispatchBatchRequest(),
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    gateway: LiveKitGateway = Depends(get_livekit_gateway),
) -> CampaignTickResultOut:
    """Trigger an immediate compliance-gated, CPS/concurrency-throttled dialer tick."""
    service = CampaignService(session, settings, gateway)
    return await service.dispatch_campaign_batch(
        organization_id=current_user.organization_id,
        campaign_id=campaign_id,
        actor_user_id=current_user.id,
        max_calls=payload.max_calls,
        bypass_calling_hours=payload.bypass_calling_hours,
    )
