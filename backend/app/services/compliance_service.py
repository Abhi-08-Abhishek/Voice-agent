from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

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
from app.services.storage_service import delete_s3_object


class PIIRedactionService:
    """Detects and redacts sensitive PII and PCI data from conversational audio transcripts."""

    CARD_REGEX = re.compile(r"\b(?:\d[ -]*?){13,19}\b")
    SSN_REGEX = re.compile(r"\b\d{3}[-\s]\d{2}[-\s]\d{4}\b")
    AADHAAR_REGEX = re.compile(r"\b\d{4}[-\s]\d{4}[-\s]\d{4}\b")
    EMAIL_REGEX = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b")
    SECRET_REGEX = re.compile(
        r"(?:password|pin|secret|cvv|cvc)[:=\s]+([A-Za-z0-9!@#$%^&*]{3,})", re.IGNORECASE
    )

    @classmethod
    def redact(cls, text: str) -> str:
        """Sanitize text by replacing sensitive identifiers with standard redaction tokens."""
        if not text:
            return ""

        def _mask_card(match: re.Match[str]) -> str:
            digits_only = re.sub(r"\D", "", match.group(0))
            if 13 <= len(digits_only) <= 19:
                return f"[CARD_REDACTED_...{digits_only[-4:]}]"
            return match.group(0)

        cleaned = cls.CARD_REGEX.sub(_mask_card, text)
        cleaned = cls.SSN_REGEX.sub("[SSN_REDACTED]", cleaned)
        cleaned = cls.AADHAAR_REGEX.sub("[AADHAAR_REDACTED]", cleaned)
        cleaned = cls.SECRET_REGEX.sub(r"secret:[REDACTED]", cleaned)
        cleaned = cls.EMAIL_REGEX.sub("[EMAIL_REDACTED]", cleaned)
        return cleaned


def _parse_hhmm(value: str, fallback: time) -> time:
    try:
        parts = value.strip().split(":")
        return time(hour=int(parts[0]), minute=int(parts[1]) if len(parts) > 1 else 0)
    except (ValueError, IndexError):
        return fallback


def evaluate_calling_window(
    *,
    timezone_name: str,
    calling_hours_json: dict[str, Any] | None = None,
    now_utc: datetime | None = None,
) -> tuple[bool, str]:
    """Evaluate local calling hours (TRAI default 09:00-21:00) in lead/org timezone."""
    try:
        tz: Any = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        try:
            tz = ZoneInfo("Asia/Kolkata")
        except ZoneInfoNotFoundError:
            tz = timezone(timedelta(hours=5, minutes=30))
        timezone_name = "Asia/Kolkata"

    now_local = (now_utc or datetime.now(UTC)).astimezone(tz)
    cfg = calling_hours_json or {}
    start_t = _parse_hhmm(str(cfg.get("start", "09:00")), time(9, 0))
    end_t = _parse_hhmm(str(cfg.get("end", "21:00")), time(21, 0))
    allowed_days = cfg.get("allowed_weekdays")
    if isinstance(allowed_days, list) and allowed_days and now_local.weekday() not in allowed_days:
        return (
            False,
            f"Weekday {now_local.strftime('%A')} outside permitted schedule ({timezone_name})",
        )

    local_t = now_local.time().replace(tzinfo=None)
    if start_t <= local_t <= end_t:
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
        tz_name = (lead.timezone if lead else None) or org.default_timezone or "Asia/Kolkata"
        within_hours, window_detail = evaluate_calling_window(
            timezone_name=tz_name,
            calling_hours_json=calling_hours_json,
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
        s3_targets: list[tuple[str, str]] = []

        for org in orgs:
            retention_days = max(1, int(org.data_retention_days or 90))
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
                s3_targets.append((rec.storage_bucket, rec.storage_key))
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

        await self._session.commit()

        for bucket, key in s3_targets:
            await delete_s3_object(bucket=bucket, storage_key=key, settings=settings)

        return RetentionSweepResultOut(
            organizations_checked=len(orgs),
            expired_recordings_deleted=expired_recordings_deleted,
            redacted_transcripts=redacted_transcripts,
            swept_at=now,
        )
