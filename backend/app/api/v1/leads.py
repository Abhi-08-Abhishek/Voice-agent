from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_roles
from app.core.config import Settings, get_settings
from app.core.exceptions import ValidationDomainError
from app.db.models.identity import User
from app.db.session import get_db_session
from app.schemas.common import MessageResponse, PaginatedResponse, PaginationMeta
from app.schemas.lead import (
    CallbackScheduleCreate,
    CallbackScheduleOut,
    CallbackScheduleUpdate,
    ComplianceCheckOut,
    ComplianceCheckRequest,
    ConsentCreate,
    ConsentOut,
    LeadCreate,
    LeadErasureRequest,
    LeadErasureResultOut,
    LeadImportResultOut,
    LeadOptOutRequest,
    LeadOut,
    LeadUpdate,
    RetentionSweepResultOut,
    SuppressionCreate,
    SuppressionOut,
)
from app.services.compliance_service import ComplianceService
from app.services.lead_service import LeadService

router = APIRouter(prefix="/leads", tags=["Leads & Compliance"])


@router.get("/compliance/suppressions", response_model=PaginatedResponse[SuppressionOut])
async def list_suppressions(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[SuppressionOut]:
    """List Do-Not-Call / opted-out phone numbers for the organization."""
    service = LeadService(session)
    items, total, total_pages = await service.list_suppressions(
        current_user.organization_id, page=page, page_size=page_size
    )
    return PaginatedResponse(
        items=[SuppressionOut.model_validate(item) for item in items],
        meta=PaginationMeta(
            page=page, page_size=page_size, total=total, total_pages=total_pages
        ),
    )


@router.post(
    "/compliance/suppressions",
    response_model=SuppressionOut,
    status_code=status.HTTP_201_CREATED,
)
async def add_suppression(
    payload: SuppressionCreate,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
) -> SuppressionOut:
    """Add a phone number directly to the organization's DND suppression list."""
    service = LeadService(session)
    entry = await service.add_suppression(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        payload=payload,
    )
    return SuppressionOut.model_validate(entry)


@router.delete("/compliance/suppressions/{suppression_id}", response_model=MessageResponse)
async def delete_suppression(
    suppression_id: uuid.UUID,
    current_user: User = Depends(require_roles("owner", "admin")),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    """Remove an entry from the suppression list."""
    service = LeadService(session)
    await service.remove_suppression(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        suppression_id=suppression_id,
    )
    return MessageResponse(message="Suppression entry removed")


@router.post("/compliance/check", response_model=ComplianceCheckOut)
async def check_outbound_compliance(
    payload: ComplianceCheckRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ComplianceCheckOut:
    """Evaluate pre-call compliance (consent, DND suppression, calling hours, trunk capacity)."""
    service = ComplianceService(session)
    result, _, _ = await service.evaluate_outbound_call(
        organization_id=current_user.organization_id,
        phone_e164=payload.phone_e164,
        lead_id=payload.lead_id,
        telephony_trunk_id=payload.telephony_trunk_id,
        call_type=payload.call_type,
        calling_hours_json=payload.calling_hours_json,
        bypass_calling_hours=payload.bypass_calling_hours,
    )
    return result


@router.post("/compliance/retention-sweep", response_model=RetentionSweepResultOut)
async def trigger_retention_sweep(
    current_user: User = Depends(require_roles("owner", "admin")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> RetentionSweepResultOut:
    """Enforce DPDP retention cutoff across expired recordings and transcripts for this org."""
    service = ComplianceService(session)
    return await service.run_dpdp_retention_sweep(
        settings=settings,
        organization_id=current_user.organization_id,
    )


@router.post("/import", response_model=LeadImportResultOut)
async def import_leads_csv(
    file: UploadFile = File(...),
    default_grant_consent: bool = Form(default=False),
    default_consent_source: str = Form(default="csv_import"),
    skip_duplicates: bool = Form(default=True),
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
) -> LeadImportResultOut:
    """Bulk-import leads from a CSV file with validation and optional initial voice consent."""
    raw_bytes = await file.read()
    if len(raw_bytes) > 5 * 1024 * 1024:
        raise ValidationDomainError("CSV upload must be 5 MB or smaller")
    service = LeadService(session)
    return await service.import_leads_csv(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        csv_bytes=raw_bytes,
        default_grant_consent=default_grant_consent,
        default_consent_source=default_consent_source,
        skip_duplicates=skip_duplicates,
    )


@router.get("/callbacks", response_model=PaginatedResponse[CallbackScheduleOut])
async def list_callbacks(
    status_filter: str | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[CallbackScheduleOut]:
    """List scheduled follow-up callbacks for the organization."""
    service = LeadService(session)
    items, total, total_pages = await service.list_callbacks(
        current_user.organization_id,
        status=status_filter,
        page=page,
        page_size=page_size,
    )
    return PaginatedResponse(
        items=[CallbackScheduleOut.model_validate(cb) for cb in items],
        meta=PaginationMeta(
            page=page, page_size=page_size, total=total, total_pages=total_pages
        ),
    )


@router.patch("/callbacks/{callback_id}", response_model=CallbackScheduleOut)
async def update_callback(
    callback_id: uuid.UUID,
    payload: CallbackScheduleUpdate,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
) -> CallbackScheduleOut:
    """Update status or schedule time for an existing callback."""
    service = LeadService(session)
    cb = await service.update_callback(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        callback_id=callback_id,
        payload=payload,
    )
    return CallbackScheduleOut.model_validate(cb)


@router.get("", response_model=PaginatedResponse[LeadOut])
async def list_leads(
    status_filter: str | None = Query(default=None, alias="status"),
    agent_id: uuid.UUID | None = Query(default=None),
    search: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> PaginatedResponse[LeadOut]:
    """List tenant leads with search, agent, and status filtering."""
    service = LeadService(session)
    items, total, total_pages = await service.list_leads(
        current_user.organization_id,
        status=status_filter,
        agent_id=agent_id,
        search=search,
        page=page,
        page_size=page_size,
    )
    return PaginatedResponse(
        items=[LeadOut.model_validate(item) for item in items],
        meta=PaginationMeta(
            page=page, page_size=page_size, total=total, total_pages=total_pages
        ),
    )


@router.post("", response_model=LeadOut, status_code=status.HTTP_201_CREATED)
async def create_lead(
    payload: LeadCreate,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
) -> LeadOut:
    """Create a lead with optional initial voice calling consent record."""
    service = LeadService(session)
    lead = await service.create_lead(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        payload=payload,
    )
    return LeadOut.model_validate(lead)


@router.get("/{lead_id}", response_model=LeadOut)
async def get_lead(
    lead_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> LeadOut:
    service = LeadService(session)
    lead = await service.get_lead(current_user.organization_id, lead_id)
    return LeadOut.model_validate(lead)


@router.patch("/{lead_id}", response_model=LeadOut)
async def update_lead(
    lead_id: uuid.UUID,
    payload: LeadUpdate,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
) -> LeadOut:
    service = LeadService(session)
    lead = await service.update_lead(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        lead_id=lead_id,
        payload=payload,
    )
    return LeadOut.model_validate(lead)


@router.delete("/{lead_id}", response_model=MessageResponse)
async def delete_lead(
    lead_id: uuid.UUID,
    current_user: User = Depends(require_roles("owner", "admin")),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    service = LeadService(session)
    await service.delete_lead(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        lead_id=lead_id,
    )
    return MessageResponse(message="Lead deleted")


@router.get("/{lead_id}/consents", response_model=list[ConsentOut])
async def list_lead_consents(
    lead_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[ConsentOut]:
    service = LeadService(session)
    records = await service.list_consents(current_user.organization_id, lead_id)
    return [ConsentOut.model_validate(r) for r in records]


@router.post("/{lead_id}/consent", response_model=ConsentOut, status_code=status.HTTP_201_CREATED)
async def record_lead_consent(
    lead_id: uuid.UUID,
    payload: ConsentCreate,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
) -> ConsentOut:
    """Append an auditable calling/recording consent event for a lead."""
    service = LeadService(session)
    record = await service.record_consent(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        lead_id=lead_id,
        payload=payload,
    )
    return ConsentOut.model_validate(record)


@router.post("/{lead_id}/opt-out", response_model=SuppressionOut)
async def opt_out_lead(
    lead_id: uuid.UUID,
    payload: LeadOptOutRequest,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
) -> SuppressionOut:
    """Immediately opt out a lead, adding their number to DND suppression."""
    service = LeadService(session)
    entry = await service.opt_out_lead(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        lead_id=lead_id,
        payload=payload,
    )
    return SuppressionOut.model_validate(entry)


@router.post(
    "/{lead_id}/erase",
    response_model=LeadErasureResultOut,
)
async def erase_lead_dpdp(
    lead_id: uuid.UUID,
    payload: LeadErasureRequest | None = None,
    current_user: User = Depends(require_roles("owner", "admin")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> LeadErasureResultOut:
    """Permanently erase lead PII, redact transcripts, and purge recordings under DPDP Act."""
    service = LeadService(session, settings)
    return await service.erase_lead_data(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        lead_id=lead_id,
        payload=payload or LeadErasureRequest(),
    )


@router.post(
    "/{lead_id}/callbacks",
    response_model=CallbackScheduleOut,
    status_code=status.HTTP_201_CREATED,
)
async def schedule_lead_callback(
    lead_id: uuid.UUID,
    payload: CallbackScheduleCreate,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
) -> CallbackScheduleOut:
    """Schedule a customer callback / follow-up reminder for a lead."""
    service = LeadService(session)
    cb = await service.create_callback(
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        lead_id=lead_id,
        payload=payload,
    )
    return CallbackScheduleOut.model_validate(cb)
