from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, datetime

from pydantic import ValidationError
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from agent_core.dates import parse_appointment_datetime
from app.core.config import Settings
from app.core.exceptions import ConflictError, NotFoundError, ValidationDomainError
from app.core.security import suppression_digest
from app.db.models.call import (
    CallAppointment,
    CallJob,
    CallOutcome,
    CallQualification,
    CallRecording,
    CallSession,
    ToolExecution,
    TranscriptSegment,
)
from app.db.models.crm import (
    CallbackSchedule,
    CampaignLead,
    ConsentRecord,
    Lead,
    SuppressionEntry,
)
from app.db.models.memory import (
    LeadMemoryDeal,
    LeadMemoryEpisodic,
    LeadMemoryProfile,
    LeadMemorySemantic,
)
from app.repositories.call_repo import CallRepository
from app.repositories.identity_repo import IdentityRepository
from app.repositories.lead_repo import LeadRepository
from app.schemas.lead import (
    CallbackScheduleCreate,
    CallbackScheduleUpdate,
    ConsentCreate,
    LeadCreate,
    LeadErasureRequest,
    LeadErasureResultOut,
    LeadImportResultOut,
    LeadImportRowError,
    LeadOptOutRequest,
    LeadUpdate,
    SuppressionCreate,
)
from app.services.compliance_service import ComplianceService


class LeadService:
    """Tenant-scoped CRUD for leads, consent records, and DND suppression list."""

    def __init__(self, session: AsyncSession, settings: Settings | None = None) -> None:
        self._session = session
        self._settings = settings
        self._repo = LeadRepository(session)
        self._identity_repo = IdentityRepository(session)
        self._compliance = ComplianceService(session)

    async def list_leads(
        self,
        organization_id: uuid.UUID,
        *,
        status: str | None = None,
        agent_id: uuid.UUID | None = None,
        search: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[Lead], int, int]:
        return await self._repo.list_leads(
            organization_id,
            status=status,
            agent_id=agent_id,
            search=search,
            page=page,
            page_size=page_size,
        )

    async def get_lead(self, organization_id: uuid.UUID, lead_id: uuid.UUID) -> Lead:
        lead = await self._repo.get_lead(organization_id, lead_id)
        if not lead:
            raise NotFoundError("Lead not found")
        return lead

    async def create_lead(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        payload: LeadCreate,
    ) -> Lead:
        existing = await self._repo.get_lead_by_phone(organization_id, payload.phone_e164)
        if existing:
            raise ConflictError("An active lead with this phone number already exists")

        lead = Lead(
            organization_id=organization_id,
            external_crm_id=payload.external_crm_id,
            full_name=payload.full_name.strip(),
            phone_e164=payload.phone_e164.strip(),
            email=str(payload.email) if payload.email else None,
            company=payload.company.strip() if payload.company else None,
            preferred_language=payload.preferred_language.strip(),
            timezone=payload.timezone
            or await CallRepository(self._session).get_timezone(organization_id),
            status=payload.status.strip(),
            assigned_agent_id=payload.assigned_agent_id,
            custom_fields_json=payload.custom_fields_json,
            notes=payload.notes,
        )
        self._repo.add_lead(lead)
        await self._session.flush()

        if payload.grant_consent:
            self._repo.add_consent(
                ConsentRecord(
                    organization_id=organization_id,
                    lead_id=lead.id,
                    phone_e164=lead.phone_e164,
                    channel="voice",
                    consent_type="outbound_sales",
                    granted=True,
                    source=payload.consent_source.strip(),
                    proof_reference=payload.consent_proof_reference,
                )
            )

        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="lead.create",
            resource_type="lead",
            resource_id=str(lead.id),
            metadata={"grant_consent": payload.grant_consent},
        )
        await self._session.commit()
        await self._session.refresh(lead)
        return lead

    async def update_lead(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        lead_id: uuid.UUID,
        payload: LeadUpdate,
    ) -> Lead:
        lead = await self.get_lead(organization_id, lead_id)
        data = payload.model_dump(exclude_unset=True)
        if "phone_e164" in data and data["phone_e164"] != lead.phone_e164:
            conflict = await self._repo.get_lead_by_phone(organization_id, data["phone_e164"])
            if conflict and conflict.id != lead.id:
                raise ConflictError("Another active lead already uses that phone number")

        for field, value in data.items():
            if field == "email" and value is not None:
                value = str(value)
            setattr(lead, field, value)

        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="lead.update",
            resource_type="lead",
            resource_id=str(lead.id),
            metadata={"fields": sorted(data.keys())},
        )
        await self._session.commit()
        await self._session.refresh(lead)
        return lead

    async def delete_lead(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        lead_id: uuid.UUID,
    ) -> None:
        lead = await self.get_lead(organization_id, lead_id)
        lead.deleted_at = datetime.now(UTC)
        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="lead.delete",
            resource_type="lead",
            resource_id=str(lead.id),
        )
        await self._session.commit()

    async def record_consent(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        lead_id: uuid.UUID,
        payload: ConsentCreate,
    ) -> ConsentRecord:
        lead = await self.get_lead(organization_id, lead_id)
        record = ConsentRecord(
            organization_id=organization_id,
            lead_id=lead.id,
            phone_e164=lead.phone_e164,
            channel=payload.channel,
            consent_type=payload.consent_type,
            granted=payload.granted,
            source=payload.source,
            proof_reference=payload.proof_reference,
            expires_at=payload.expires_at,
        )
        self._repo.add_consent(record)
        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="lead.consent_recorded",
            resource_type="lead",
            resource_id=str(lead.id),
            metadata={"granted": payload.granted, "source": payload.source},
        )
        await self._session.commit()
        await self._session.refresh(record)
        return record

    async def list_consents(
        self, organization_id: uuid.UUID, lead_id: uuid.UUID
    ) -> list[ConsentRecord]:
        lead = await self.get_lead(organization_id, lead_id)
        return await self._repo.list_consents_for_phone(organization_id, lead.phone_e164)

    async def opt_out_lead(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        lead_id: uuid.UUID,
        payload: LeadOptOutRequest,
    ) -> SuppressionEntry:
        lead = await self.get_lead(organization_id, lead_id)
        lead.status = "opted_out"
        entry = await self._compliance.record_opt_out(
            organization_id=organization_id,
            phone_e164=lead.phone_e164,
            reason=payload.reason,
            lead_id=lead.id,
            source_call_id=payload.source_call_id,
            actor_user_id=actor_user_id,
        )
        await self._session.commit()
        await self._session.refresh(entry)
        return entry

    async def list_suppressions(
        self, organization_id: uuid.UUID, *, page: int = 1, page_size: int = 50
    ) -> tuple[list[SuppressionEntry], int, int]:
        return await self._repo.list_suppressions(organization_id, page=page, page_size=page_size)

    async def add_suppression(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        payload: SuppressionCreate,
    ) -> SuppressionEntry:
        entry = await self._compliance.record_opt_out(
            organization_id=organization_id,
            phone_e164=payload.phone_e164.strip(),
            reason=payload.reason,
            source_call_id=payload.source_call_id,
            actor_user_id=actor_user_id,
        )
        await self._session.commit()
        await self._session.refresh(entry)
        return entry

    async def remove_suppression(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        suppression_id: uuid.UUID,
    ) -> None:
        entry = await self._repo.get_suppression_by_id(organization_id, suppression_id)
        if not entry:
            raise NotFoundError("Suppression entry not found")
        phone = entry.phone_e164
        await self._repo.delete_suppression(entry)
        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="compliance.suppression_removed",
            resource_type="suppression_entry",
            resource_id=phone,
        )
        await self._session.commit()

    async def import_leads_csv(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        csv_bytes: bytes,
        default_grant_consent: bool = False,
        default_consent_source: str = "csv_import",
        skip_duplicates: bool = True,
    ) -> LeadImportResultOut:
        """Bulk-import leads from UTF-8 CSV with Pydantic validation and optional consent."""
        try:
            decoded = csv_bytes.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValidationDomainError("CSV file must be UTF-8 encoded") from exc

        reader = csv.DictReader(io.StringIO(decoded))
        if not reader.fieldnames:
            raise ValidationDomainError("CSV file is missing a header row")

        normalized_fields = {f.strip().lower() for f in reader.fieldnames if f}
        if "full_name" not in normalized_fields or "phone_e164" not in normalized_fields:
            raise ValidationDomainError(
                "CSV header must include at least 'full_name' and 'phone_e164' columns"
            )

        rows = list(reader)
        candidate_phones = [
            str(r.get("phone_e164") or r.get("PHONE_E164") or "").strip() for r in rows
        ]
        existing_phones = await self._repo.list_existing_phones(
            organization_id, [p for p in candidate_phones if p]
        )

        created_ids: list[uuid.UUID] = []
        errors: list[LeadImportRowError] = []
        skipped = 0
        seen_in_file: set[str] = set()

        for idx, raw_row in enumerate(rows, start=2):
            row = {
                str(k).strip().lower(): (v.strip() if isinstance(v, str) else v)
                for k, v in raw_row.items()
                if k
            }
            phone = str(row.get("phone_e164") or "").strip()
            if phone and not phone.startswith("+") and phone.isdigit():
                phone = f"+{phone}"

            if phone in existing_phones or phone in seen_in_file:
                if skip_duplicates:
                    skipped += 1
                    continue
                errors.append(
                    LeadImportRowError(
                        row_number=idx,
                        phone_e164=phone or None,
                        error="Duplicate phone number",
                    )
                )
                continue

            row_consent_raw = str(row.get("grant_consent") or "").lower()
            grant_consent = (
                row_consent_raw in {"1", "true", "yes", "y"}
                if row_consent_raw
                else default_grant_consent
            )

            try:
                payload = LeadCreate(
                    full_name=str(row.get("full_name") or ""),
                    phone_e164=phone,
                    email=row.get("email") or None,
                    company=row.get("company") or None,
                    preferred_language=row.get("preferred_language") or "en",
                    timezone=row.get("timezone") or None,
                    status=row.get("status") or "new",
                    external_crm_id=row.get("external_crm_id") or None,
                    notes=row.get("notes") or None,
                    grant_consent=grant_consent,
                    consent_source=row.get("consent_source") or default_consent_source,
                    consent_proof_reference=row.get("consent_proof_reference") or None,
                )
            except ValidationError as exc:
                errors.append(
                    LeadImportRowError(
                        row_number=idx,
                        phone_e164=phone or None,
                        error=exc.errors()[0].get("msg", "Invalid row data"),
                    )
                )
                continue

            lead = Lead(
                organization_id=organization_id,
                external_crm_id=payload.external_crm_id,
                full_name=payload.full_name.strip(),
                phone_e164=payload.phone_e164,
                email=str(payload.email) if payload.email else None,
                company=payload.company.strip() if payload.company else None,
                preferred_language=payload.preferred_language.strip(),
                timezone=payload.timezone.strip(),
                status=payload.status.strip(),
                custom_fields_json=payload.custom_fields_json,
                notes=payload.notes,
            )
            self._repo.add_lead(lead)
            await self._session.flush()

            if payload.grant_consent:
                self._repo.add_consent(
                    ConsentRecord(
                        organization_id=organization_id,
                        lead_id=lead.id,
                        phone_e164=lead.phone_e164,
                        channel="voice",
                        consent_type="outbound_sales",
                        granted=True,
                        source=payload.consent_source.strip(),
                        proof_reference=payload.consent_proof_reference,
                    )
                )

            seen_in_file.add(lead.phone_e164)
            created_ids.append(lead.id)

        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="lead.import",
            resource_type="lead",
            resource_id=str(organization_id),
            metadata={
                "total_rows": len(rows),
                "created_count": len(created_ids),
                "skipped_count": skipped,
                "error_count": len(errors),
            },
        )
        await self._session.commit()

        return LeadImportResultOut(
            total_rows=len(rows),
            created_count=len(created_ids),
            skipped_count=skipped,
            error_count=len(errors),
            created_lead_ids=created_ids,
            errors=errors,
        )

    async def list_callbacks(
        self,
        organization_id: uuid.UUID,
        *,
        status: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[CallbackSchedule], int, int]:
        return await self._repo.list_callbacks(
            organization_id, status=status, page=page, page_size=page_size
        )

    async def create_callback(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        lead_id: uuid.UUID,
        payload: CallbackScheduleCreate,
    ) -> CallbackSchedule:
        lead = await self.get_lead(organization_id, lead_id)
        timezone_name = payload.timezone or await CallRepository(self._session).get_timezone(
            organization_id, lead.id
        )
        try:
            scheduled_for, _ = parse_appointment_datetime(
                payload.scheduled_for.isoformat(), timezone_name
            )
        except ValueError as exc:
            raise ValidationDomainError(str(exc)) from exc
        cb = CallbackSchedule(
            organization_id=organization_id,
            lead_id=lead.id,
            campaign_id=payload.campaign_id,
            source_call_id=payload.source_call_id,
            scheduled_for=scheduled_for,
            timezone=timezone_name,
            notes=payload.notes,
            status="pending",
        )
        self._repo.add_callback(cb)
        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="lead.callback_scheduled",
            resource_type="lead",
            resource_id=str(lead.id),
            metadata={"scheduled_for": payload.scheduled_for.isoformat()},
        )
        await self._session.commit()
        await self._session.refresh(cb)
        return cb

    async def update_callback(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        callback_id: uuid.UUID,
        payload: CallbackScheduleUpdate,
    ) -> CallbackSchedule:
        cb = await self._repo.get_callback(organization_id, callback_id)
        if not cb:
            raise NotFoundError("Callback schedule not found")
        updates = payload.model_dump(exclude_unset=True)
        if payload.scheduled_for:
            try:
                updates["scheduled_for"], _ = parse_appointment_datetime(
                    payload.scheduled_for.isoformat(), payload.timezone or cb.timezone
                )
            except ValueError as exc:
                raise ValidationDomainError(str(exc)) from exc
        for field, value in updates.items():
            setattr(cb, field, value)
        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="lead.callback_updated",
            resource_type="callback_schedule",
            resource_id=str(cb.id),
            metadata={"status": cb.status},
        )
        await self._session.commit()
        await self._session.refresh(cb)
        return cb

    async def erase_lead_data(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        lead_id: uuid.UUID,
        payload: LeadErasureRequest,
    ) -> LeadErasureResultOut:
        """Execute DPDP Act 2023 erasure across lead, calls, transcripts, and recordings."""
        lead = await self._repo.get_lead(organization_id, lead_id, include_deleted=True)
        if not lead:
            raise NotFoundError("Lead not found")

        now = datetime.now(UTC)
        original_phone = lead.phone_e164
        original_email = lead.email
        erased_token = f"erased:{lead.id.hex[:24]}"

        await self._session.execute(select(Lead.id).where(Lead.id == lead.id).with_for_update())
        lead.full_name = "Erased Individual"
        lead.phone_e164 = erased_token
        lead.email = None
        lead.company = None
        lead.external_crm_id = None
        lead.custom_fields_json = {}
        lead.notes = None
        lead.status = "erased"
        lead.deleted_at = lead.deleted_at or now

        # Match calls either explicitly linked to lead_id or dialing the original phone
        call_stmt = select(CallSession).where(
            CallSession.organization_id == organization_id,
            or_(
                CallSession.lead_id == lead.id,
                CallSession.from_number == original_phone,
                CallSession.to_number == original_phone,
            ),
        )
        matched_calls = list(
            (await self._session.execute(call_stmt.with_for_update())).scalars().all()
        )
        if any(call.status in {"initiated", "ringing", "in_progress"} for call in matched_calls):
            from app.core.exceptions import ConflictError

            raise ConflictError("End this lead's active calls before erasing their data")
        call_ids = [c.id for c in matched_calls]
        for call in matched_calls:
            call.termination_reason = "data_erased"
            if call.from_number == original_phone:
                call.from_number = erased_token
            if call.to_number == original_phone:
                call.to_number = erased_token

        redacted_transcripts = 0
        deleted_recordings = 0
        if call_ids:
            tr_res = await self._session.execute(
                update(TranscriptSegment)
                .where(
                    TranscriptSegment.organization_id == organization_id,
                    TranscriptSegment.call_session_id.in_(call_ids),
                    TranscriptSegment.text != "[REDACTED BY DPDP ERASURE]",
                )
                .values(text="[REDACTED BY DPDP ERASURE]")
            )
            redacted_transcripts = int(tr_res.rowcount or 0)

            await self._session.execute(
                update(CallQualification)
                .where(
                    CallQualification.organization_id == organization_id,
                    CallQualification.call_session_id.in_(call_ids),
                )
                .values(answers_json={})
            )
            await self._session.execute(
                update(CallOutcome)
                .where(
                    CallOutcome.organization_id == organization_id,
                    CallOutcome.call_session_id.in_(call_ids),
                )
                .values(
                    summary="[REDACTED BY DPDP ERASURE]",
                    objections_json=[],
                    next_step=None,
                    follow_up_date=None,
                    qa_rubric_json=None,
                    sentiment=None,
                )
            )

            rec_rows = list(
                (
                    await self._session.execute(
                        select(CallRecording).where(
                            CallRecording.organization_id == organization_id,
                            CallRecording.call_session_id.in_(call_ids),
                            CallRecording.deleted_at.is_(None),
                        )
                    )
                )
                .scalars()
                .all()
            )
            for rec in rec_rows:
                rec.deleted_at = now
            deleted_recordings = len(rec_rows)

        for model in (LeadMemoryProfile, LeadMemorySemantic, LeadMemoryEpisodic):
            await self._session.execute(
                delete(model).where(
                    model.organization_id == organization_id,
                    or_(model.lead_id == lead.id, model.phone_e164 == original_phone),
                )
            )
        await self._session.execute(
            delete(LeadMemoryDeal).where(
                LeadMemoryDeal.organization_id == organization_id,
                LeadMemoryDeal.lead_id == lead.id,
            )
        )
        if call_ids:
            await self._session.execute(
                update(ToolExecution)
                .where(
                    ToolExecution.organization_id == organization_id,
                    ToolExecution.call_session_id.in_(call_ids),
                )
                .values(arguments_json={}, result_json={}, status="redacted")
            )
            await self._session.execute(
                update(CallAppointment)
                .where(
                    CallAppointment.organization_id == organization_id,
                    or_(
                        CallAppointment.lead_id == lead.id,
                        CallAppointment.call_session_id.in_(call_ids),
                    ),
                )
                .values(
                    attendee_name="Erased Individual",
                    attendee_email=None,
                    attendee_phone=None,
                    meeting_title="Erased appointment",
                    notes=None,
                    meeting_url=None,
                    external_event_id=None,
                    status="cancelled",
                )
            )
        await self._session.execute(
            update(CallJob)
            .where(
                CallJob.organization_id == organization_id,
                CallJob.lead_id == lead.id,
            )
            .values(error_message=None, status="cancelled")
        )

        consent_res = await self._session.execute(
            update(ConsentRecord)
            .where(
                ConsentRecord.organization_id == organization_id,
                or_(
                    ConsentRecord.lead_id == lead.id,
                    ConsentRecord.phone_e164 == original_phone,
                ),
            )
            .values(
                phone_e164=erased_token,
                proof_reference=None,
                granted=False,
            )
        )
        redacted_consents = int(consent_res.rowcount or 0)

        cb_res = await self._session.execute(
            update(CallbackSchedule)
            .where(
                CallbackSchedule.organization_id == organization_id,
                CallbackSchedule.lead_id == lead.id,
            )
            .values(status="cancelled", notes=None)
        )
        cancelled_callbacks = int(cb_res.rowcount or 0)

        await self._session.execute(
            update(CampaignLead)
            .where(
                CampaignLead.organization_id == organization_id,
                CampaignLead.lead_id == lead.id,
                CampaignLead.state.in_(["pending", "dialing", "retry_scheduled"]),
            )
            .values(state="opted_out", next_attempt_at=None)
        )

        suppressions_processed = 0
        if not original_phone.startswith("erased:"):
            if self._settings is None:
                raise ValueError("Erasure requires configured suppression hashing")
            hashed_phone = suppression_digest(
                original_phone, organization_id, self._settings.suppression_hash_key
            )
            sup_res = await self._session.execute(
                update(SuppressionEntry)
                .where(
                    SuppressionEntry.organization_id == organization_id,
                    SuppressionEntry.phone_e164 == original_phone,
                )
                .values(phone_e164=hashed_phone, reason="Suppressed after erasure")
            )
            suppressions_processed = int(sup_res.rowcount or 0)

        from sqlalchemy import String, cast

        from app.db.models.identity import AuditEvent

        related = [AuditEvent.resource_id.in_([str(lead.id), original_phone, *map(str, call_ids)])]
        for identifier in (original_phone, original_email):
            if identifier:
                related.append(
                    cast(AuditEvent.metadata_json, String).contains(identifier, autoescape=True)
                )
        await self._session.execute(
            update(AuditEvent)
            .where(AuditEvent.organization_id == organization_id, or_(*related))
            .values(metadata_json={"redacted": "data_erased"}, ip_address=None)
        )

        audit_event = self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="lead.dpdp_erase",
            resource_type="lead",
            resource_id=str(lead.id),
            metadata={
                "reason": payload.reason,
                "preserve_suppression_hash": payload.preserve_suppression_hash,
                "anonymized_calls": len(call_ids),
                "redacted_transcripts": redacted_transcripts,
                "deleted_recordings": deleted_recordings,
            },
        )
        await self._session.flush()
        audit_id = audit_event.id
        await self._session.commit()

        if self._settings is not None:
            from app.services.storage_service import purge_deleted_recordings

            deleted_recordings = await purge_deleted_recordings(
                self._session, self._settings, organization_id, call_ids=call_ids
            )

        pending_deletions = await self._session.scalar(
            select(func.count())
            .select_from(CallRecording)
            .where(
                CallRecording.organization_id == organization_id,
                CallRecording.call_session_id.in_(call_ids),
                CallRecording.deleted_at.is_not(None),
                CallRecording.storage_key != "",
            )
        )
        return LeadErasureResultOut(
            lead_id=lead.id,
            erased_at=now,
            anonymized_calls=len(call_ids),
            redacted_transcripts=redacted_transcripts,
            deleted_recordings=deleted_recordings,
            pending_recording_deletions=pending_deletions,
            redacted_consents=redacted_consents,
            cancelled_callbacks=cancelled_callbacks,
            suppressions_processed=suppressions_processed,
            audit_log_id=audit_id,
        )
