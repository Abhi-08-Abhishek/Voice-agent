from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_livekit_gateway, require_roles
from app.core.config import Settings, get_settings
from app.db.models.identity import User
from app.db.session import get_db_session
from app.schemas.common import MessageResponse, PaginatedResponse, PaginationMeta
from app.schemas.provider import (
    ProviderCategory,
    ProviderCreate,
    ProviderOut,
    ProviderTestOut,
    ProviderUpdate,
    TelephonyTrunkCreate,
    TelephonyTrunkOut,
    TelephonyTrunkUpdate,
)
from app.schemas.telephony import DetectNumberOut, DetectNumberRequest, TrunkSyncOut
from app.services.provider_service import ProviderService
from app.services.telephony_service import LiveKitGateway, TelephonyService

router = APIRouter(tags=["Providers & Telephony"])


@router.get("/providers", response_model=PaginatedResponse[ProviderOut])
async def list_providers(
    category: ProviderCategory | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> PaginatedResponse[ProviderOut]:
    """List organization AI & MCP provider configurations (secrets masked)."""
    service = ProviderService(session, settings)
    items, total, total_pages = await service.list_providers(
        current_user.organization_id,
        category=category,
        page=page,
        page_size=page_size,
    )
    return PaginatedResponse(
        items=[ProviderOut.model_validate(item) for item in items],
        meta=PaginationMeta(page=page, page_size=page_size, total=total, total_pages=total_pages),
    )


@router.post("/providers", response_model=ProviderOut, status_code=status.HTTP_201_CREATED)
async def create_provider(
    payload: ProviderCreate,
    current_user: User = Depends(require_roles("owner", "admin")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> ProviderOut:
    """Create an encrypted STT, TTS, LLM, Realtime, or MCP provider configuration."""
    service = ProviderService(session, settings)
    provider = await service.create_provider(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        payload=payload,
    )
    return ProviderOut.model_validate(provider)


@router.patch("/providers/{provider_id}", response_model=ProviderOut)
async def update_provider(
    provider_id: uuid.UUID,
    payload: ProviderUpdate,
    current_user: User = Depends(require_roles("owner", "admin")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> ProviderOut:
    """Update provider config or rotate encrypted credentials."""
    service = ProviderService(session, settings)
    provider = await service.update_provider(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        provider_id=provider_id,
        payload=payload,
    )
    return ProviderOut.model_validate(provider)


@router.post("/providers/{provider_id}/test", response_model=ProviderTestOut)
async def test_provider(
    provider_id: uuid.UUID,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> ProviderTestOut:
    """Verify live connectivity for a saved provider (such as Neo4j Graph DB)."""
    service = ProviderService(session, settings)
    return await service.test_provider(
        organization_id=current_user.organization_id,
        provider_id=provider_id,
    )


@router.delete("/providers/{provider_id}", response_model=MessageResponse)
async def delete_provider(
    provider_id: uuid.UUID,
    current_user: User = Depends(require_roles("owner", "admin")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> MessageResponse:
    """Delete a provider configuration."""
    service = ProviderService(session, settings)
    await service.delete_provider(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        provider_id=provider_id,
    )
    return MessageResponse(message="Provider configuration deleted")


@router.get("/telephony/trunks", response_model=PaginatedResponse[TelephonyTrunkOut])
async def list_telephony_trunks(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> PaginatedResponse[TelephonyTrunkOut]:
    """List Twilio Elastic SIP / BYOC trunks configured for the organization."""
    service = ProviderService(session, settings)
    items, total, total_pages = await service.list_trunks(
        current_user.organization_id, page=page, page_size=page_size
    )
    return PaginatedResponse(
        items=[TelephonyTrunkOut.model_validate(item) for item in items],
        meta=PaginationMeta(page=page, page_size=page_size, total=total, total_pages=total_pages),
    )


@router.post(
    "/telephony/trunks",
    response_model=TelephonyTrunkOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_telephony_trunk(
    payload: TelephonyTrunkCreate,
    current_user: User = Depends(require_roles("owner", "admin")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> TelephonyTrunkOut:
    """Register an encrypted Twilio Elastic SIP or BYOC trunk."""
    service = ProviderService(session, settings)
    trunk = await service.create_trunk(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        payload=payload,
    )
    return TelephonyTrunkOut.model_validate(trunk)


@router.patch("/telephony/trunks/{trunk_id}", response_model=TelephonyTrunkOut)
async def update_telephony_trunk(
    trunk_id: uuid.UUID,
    payload: TelephonyTrunkUpdate,
    current_user: User = Depends(require_roles("owner", "admin")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> TelephonyTrunkOut:
    """Update telephony trunk settings or rotate SIP auth credentials."""
    service = ProviderService(session, settings)
    trunk = await service.update_trunk(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        trunk_id=trunk_id,
        payload=payload,
    )
    return TelephonyTrunkOut.model_validate(trunk)


@router.delete("/telephony/trunks/{trunk_id}", response_model=MessageResponse)
async def delete_telephony_trunk(
    trunk_id: uuid.UUID,
    current_user: User = Depends(require_roles("owner", "admin")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> MessageResponse:
    """Delete a telephony trunk."""
    service = ProviderService(session, settings)
    await service.delete_trunk(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        trunk_id=trunk_id,
    )
    return MessageResponse(message="Telephony trunk deleted")


@router.post("/telephony/trunks/{trunk_id}/sync-livekit", response_model=TrunkSyncOut)
async def sync_telephony_trunk_to_livekit(
    trunk_id: uuid.UUID,
    current_user: User = Depends(require_roles("owner", "admin")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    gateway: LiveKitGateway = Depends(get_livekit_gateway),
) -> TrunkSyncOut:
    """Provision/sync the SIP trunk & inbound dispatch rule on LiveKit SIP."""
    service = TelephonyService(session, settings, gateway=gateway)
    return await service.sync_trunk_to_livekit(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        trunk_id=trunk_id,
    )


@router.post("/telephony/detect-number", response_model=DetectNumberOut)
async def detect_trunk_phone_number(
    payload: DetectNumberRequest,
    current_user: User = Depends(get_current_user),
) -> DetectNumberOut:
    """Auto-detect active phone number/caller ID from carrier credentials."""
    from app.services.telephony_service import detect_twilio_phone_number

    if payload.carrier == "twilio":
        num = await detect_twilio_phone_number(
            payload.account_sid.strip(), payload.auth_token.strip()
        )
        if num:
            return DetectNumberOut(
                phone_number=num,
                detected=True,
                message=f"Detected Twilio phone number: {num}",
            )
        return DetectNumberOut(
            phone_number=None,
            detected=False,
            message="No active phone numbers detected for this Twilio account.",
        )
    return DetectNumberOut(
        phone_number=None,
        detected=False,
        message=f"Auto-detection is not supported for carrier {payload.carrier}.",
    )
