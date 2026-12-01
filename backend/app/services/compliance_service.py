from __future__ import annotations

import uuid
from datetime import UTC, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from agent_core.guardrails import redact_pii
from app.core.config import Settings
from app.core.exceptions import NotFoundError, ValidationDomainError
from app.db.models.call import CallRecording, TranscriptSegment
from app.db.models.crm import ConsentRecord, Lead, SuppressionEntry
from app.db.models.identity import Organization
from app.db.models.provider import TelephonyTrunk
from app.repositories.call_repo import CallRepository
from app.repositories.identity_repo import IdentityRepository
from app.repositories.lead_repo import LeadRepository
from app.repositories.provider_repo import ProviderRepository
from app.schemas.lead import ComplianceCheckOut, RetentionSweepResultOut


class PIIRedactionService:
    """Detects and redacts sensitive PII and PCI data from conversational audio transcripts."""

    @classmethod
    def redact(cls, text: str) -> str:
        """Sanitize text by replacing sensitive identifiers with standard redaction tokens."""
        return redact_pii(text, redact_email_and_secrets=True)


def evaluate_calling_window(
    *,
    timezone_name: str,
    calling_hours_json: dict[str, Any] | None = None,
    now_utc: datetime | None = None,
) -> tuple[bool, str]:
    """Evaluate the explicitly configured local calling window."""
    from app.schemas.common import CallingHoursConfig

    try:
        tz = ZoneInfo(timezone_name)
        cfg = CallingHoursConfig.model_validate(calling_hours_json or {})
    except (ZoneInfoNotFoundError, ValueError):
        return False, "Configure a valid timezone and calling window before dialing"
    now_local = (now_utc or datetime.now(UTC)).astimezone(tz)
    start_t, end_t = time.fromisoformat(cfg.start), time.fromisoformat(cfg.end)
    if cfg.allowed_weekdays is not None and now_local.weekday() not in cfg.allowed_weekdays:
        return False, f"{now_local.strftime('%A')} is outside the configured calling days"
    local_t = now_local.time().replace(tzinfo=None)
    if (
        (start_t <= local_t <= end_t)
        if start_t <= end_t
        else (local_t >= start_t or local_t <= end_t)
    ):
        return (
            True,
            f"{local_t.strftime('%H:%M')} {timezone_name} within "
            f"{start_t.strftime('%H:%M')}-{end_t.strftime('%H:%M')}",
        )
    return (
        False,
        f"{local_t.strftime('%H:%M')} {timezone_name} outside permitted window "
        f"{start_t.strftime('%H:%M')}-{end_t.strftime('%H:%M')}",
    )


class ComplianceService:
    """Enforces consent, DND/suppression, calling hours, DLT metadata, and trunk caps."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._lead_repo = LeadRepository(session)
        self._identity_repo = IdentityRepository(session)
        self._provider_repo = ProviderRepository(session)
        self._call_repo = CallRepository(session)

    async def evaluate_outbound_call(
        self,
        *,
        organization_id: uuid.UUID,
        phone_e164: str | None = None,
        lead_id: uuid.UUID | None = None,
        telephony_trunk_id: uuid.UUID | None = None,
        call_type: str = "promotional_140",
        calling_hours_json: dict[str, Any] | None = None,
        bypass_calling_hours: bool = False,
        now_utc: datetime | None = None,
    ) -> tuple[ComplianceCheckOut, Lead | None, TelephonyTrunk | None]:
        """Validate every outbound compliance & capacity invariant prior to SIP dialing."""
        lead: Lead | None = None
        if lead_id is not None:
            lead = await self._lead_repo.get_lead(organization_id, lead_id)
            if not lead:
                raise NotFoundError("Lead not found")
            resolved_phone = lead.phone_e164
        elif phone_e164:
            resolved_phone = phone_e164.strip()
            lead = await self._lead_repo.get_lead_by_phone(organization_id, resolved_phone)
        else:
            raise ValidationDomainError("Either lead_id or to_number / phone_e164 is required")

        org: Organization | None = await self._identity_repo.get_organization_by_id(organization_id)
        if not org or not org.is_active:
            raise ValidationDomainError("Organization is inactive")

        reasons: list[str] = []

        # 1. Suppression / DND check (never bypassed)
        suppression = await self._lead_repo.get_suppression(organization_id, resolved_phone)
        is_suppressed = suppression is not None
        if suppression:
            reasons.append(f"Suppressed / DND ({suppression.reason})")

        # 2. Explicit voice consent check
        has_valid_consent = await self._lead_repo.has_valid_consent(
            organization_id, resolved_phone, channel="voice"
        )
        if call_type != "internal_test" and not has_valid_consent:
            reasons.append("No active granted voice consent record on file")

        # 3. Calling hours check
        tz_name = (lead.timezone if lead else None) or org.default_timezone
        within_hours, window_detail = evaluate_calling_window(
            timezone_name=tz_name,
            calling_hours_json=calling_hours_json
            or org.compliance_settings_json.get("calling_hours"),
            now_utc=now_utc,
        )
        if call_type == "internal_test" and bypass_calling_hours:
            within_hours = True
            window_detail = f"Bypassed for internal_test ({window_detail})"
        elif not within_hours:
            reasons.append(window_detail)

        # 4. Trunk & capacity check
        trunk: TelephonyTrunk | None = None
        if telephony_trunk_id is not None:
            trunk = await self._provider_repo.get_trunk(organization_id, telephony_trunk_id)
        else:
            trunk = await self._provider_repo.get_default_outbound_trunk(organization_id)

        trunk_available = False
        if not trunk:
            reasons.append("No active outbound SIP trunk configured")
        elif not trunk.is_active or trunk.direction not in {"outbound", "both"}:
            reasons.append(f"SIP trunk '{trunk.name}' is inactive or not enabled for outbound")
        else:
            if trunk.caller_id_series in {"140", "160"} and not org.dlt_entity_id:
                reasons.append(
                    "Organization DLT Entity ID is required for TRAI 140/160 series trunks"
                )
            active_calls = await self._call_repo.count_active_calls_for_trunk(
                organization_id, trunk.id
            )
            if active_calls >= trunk.max_concurrent_calls:
                reasons.append(
                    f"Trunk concurrency limit reached ({active_calls}/{trunk.max_concurrent_calls})"
                )
            else:
                trunk_available = True

        result = ComplianceCheckOut(
            allowed=len(reasons) == 0,
            phone_e164=resolved_phone,
            lead_id=lead.id if lead else None,
            call_type=call_type,
            reasons=reasons,
            is_suppressed=is_suppressed,
            has_valid_consent=has_valid_consent,
            within_calling_hours=within_hours,
            calling_window_detail=window_detail,
            trunk_available=trunk_available,
        )
        return result, lead, trunk

    async def record_opt_out(
        self,
        *,
        organization_id: uuid.UUID,
        phone_e164: str,
        reason: str,
        lead_id: uuid.UUID | None = None,
        source_call_id: uuid.UUID | None = None,
        actor_user_id: uuid.UUID | None = None,
    ) -> SuppressionEntry:
        """Persist immediate DND suppression + revoked consent record + audit event."""
        if lead_id is None:
            matched_lead = await self._lead_repo.get_lead_by_phone(organization_id, phone_e164)
            if matched_lead:
                lead_id = matched_lead.id
                matched_lead.status = "opted_out"

        suppression = await self._lead_repo.upsert_suppression(
            organization_id=organization_id,
            phone_e164=phone_e164,
            reason=reason,
            source_call_id=source_call_id,
        )
        self._lead_repo.add_consent(
            ConsentRecord(
                organization_id=organization_id,
                lead_id=lead_id,
                phone_e164=phone_e164,
                channel="voice",
                consent_type="outbound_sales",
                granted=False,
                source=reason,
                proof_reference=str(source_call_id) if source_call_id else None,
            )
        )
        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="compliance.opt_out",
            resource_type="suppression_entry",
            resource_id=phone_e164,
            metadata={
                "reason": reason,
                "source_call_id": str(source_call_id) if source_call_id else None,
            },
        )
        return suppression

    async def run_dpdp_retention_sweep(
        self,
        *,
        settings: Settings,
        organization_id: uuid.UUID | None = None,
        now_utc: datetime | None = None,
    ) -> RetentionSweepResultOut:
        """Enforce organization data_retention_days and CallRecording.retention_until expiry."""
        now = now_utc or datetime.now(UTC)
        org_stmt = select(Organization).where(Organization.is_active.is_(True))
        if organization_id is not None:
            org_stmt = org_stmt.where(Organization.id == organization_id)
        orgs = list((await self._session.execute(org_stmt)).scalars().all())

        expired_recordings_deleted = 0
        redacted_transcripts = 0

        for org in orgs:
            retention_days = int(org.data_retention_days)
            if retention_days < 1:
                raise ValidationDomainError("Organization retention days must be positive")
            cutoff = now - timedelta(days=retention_days)

            rec_stmt = select(CallRecording).where(
                CallRecording.organization_id == org.id,
                CallRecording.deleted_at.is_(None),
                or_(
                    CallRecording.retention_until <= now,
                    CallRecording.created_at < cutoff,
                ),
            )
            expired_recs = list((await self._session.execute(rec_stmt)).scalars().all())
            for rec in expired_recs:
                rec.deleted_at = now
            expired_recordings_deleted += len(expired_recs)

            tr_res = await self._session.execute(
                update(TranscriptSegment)
                .where(
                    TranscriptSegment.organization_id == org.id,
                    TranscriptSegment.created_at < cutoff,
                    TranscriptSegment.text != "[EXPIRED BY RETENTION POLICY]",
                    TranscriptSegment.text != "[REDACTED BY DPDP ERASURE]",
                )
                .values(text="[EXPIRED BY RETENTION POLICY]")
            )
            redacted_transcripts += int(tr_res.rowcount or 0)

            from app.db.models.call import (
                CallOutcome,
                CallQualification,
                CallSession,
                ToolExecution,
            )
            from app.db.models.memory import (
                LeadMemoryDeal,
                LeadMemoryEpisodic,
                LeadMemoryProfile,
                LeadMemorySemantic,
            )

            expired_calls = select(CallSession.id).where(
                CallSession.organization_id == org.id,
                CallSession.started_at < cutoff,
                CallSession.status.not_in(["initiated", "ringing", "in_progress"]),
            )
            await self._session.execute(
                update(CallSession)
                .where(
                    CallSession.id.in_(expired_calls),
                    or_(
                        CallSession.termination_reason.is_(None),
                        CallSession.termination_reason != "data_erased",
                    ),
                )
                .values(termination_reason="data_expired", from_number=None, to_number=None)
            )
            for model, values in (
                (
                    CallOutcome,
                    {
                        "summary": None,
                        "objections_json": [],
                        "next_step": None,
                        "qa_rubric_json": None,
                        "follow_up_date": None,
                        "sentiment": None,
                    },
                ),
                (CallQualification, {"answers_json": {}}),
                (ToolExecution, {"arguments_json": {}, "result_json": {}, "status": "redacted"}),
            ):
                await self._session.execute(
                    update(model)
                    .where(
                        model.organization_id == org.id, model.call_session_id.in_(expired_calls)
                    )
                    .values(**values)
                )
            for model in (
                LeadMemoryProfile,
                LeadMemorySemantic,
                LeadMemoryEpisodic,
                LeadMemoryDeal,
            ):
                await self._session.execute(
                    delete(model).where(model.organization_id == org.id, model.updated_at < cutoff)
                )

        await self._session.commit()

        from app.services.storage_service import purge_deleted_recordings

        expired_recordings_deleted = await purge_deleted_recordings(
            self._session, settings, organization_id
        )

        return RetentionSweepResultOut(
            organizations_checked=len(orgs),
            expired_recordings_deleted=expired_recordings_deleted,
            redacted_transcripts=redacted_transcripts,
            swept_at=now,
        )
