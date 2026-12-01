from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import NotFoundError, ValidationDomainError
from app.db.models.call import CallJob, CallSession
from app.db.models.crm import Campaign, CampaignLead
from app.db.models.provider import TelephonyTrunk
from app.repositories.agent_repo import AgentRepository
from app.repositories.campaign_repo import CampaignRepository
from app.repositories.identity_repo import IdentityRepository
from app.repositories.lead_repo import LeadRepository
from app.repositories.provider_repo import ProviderRepository
from app.schemas.campaign import (
    CampaignCreate,
    CampaignDetailOut,
    CampaignEnrollLeadsRequest,
    CampaignEnrollResultOut,
    CampaignLeadOut,
    CampaignOut,
    CampaignSummaryStats,
    CampaignTickResultOut,
    CampaignUpdate,
)
from app.schemas.telephony import OutboundCallRequest
from app.services.compliance_service import ComplianceService
from app.services.telephony_service import LiveKitGateway, LiveKitSDKGateway, TelephonyService

logger = structlog.get_logger(__name__)


def _normalize_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _stats_from_counts(counts: dict[str, int]) -> CampaignSummaryStats:
    return CampaignSummaryStats(
        total_leads=counts.get("total_leads", 0),
        pending=counts.get("pending", 0),
        dialing=counts.get("dialing", 0),
        retry_scheduled=counts.get("retry_scheduled", 0),
        completed=counts.get("completed", 0),
        failed=counts.get("failed", 0),
        opted_out=counts.get("opted_out", 0),
        skipped_compliance=counts.get("skipped_compliance", 0),
        voicemail_amd=counts.get("voicemail_amd", 0),
    )


class CampaignService:
    """Tenant-scoped outbound campaign management, lead enrollment, and throttled dialing."""

    def __init__(
        self,
        session: AsyncSession,
        settings: Settings,
        gateway: LiveKitGateway | None = None,
    ) -> None:
        self._session = session
        self._settings = settings
        self._gateway = gateway or LiveKitSDKGateway(settings)
        self._repo = CampaignRepository(session)
        self._agent_repo = AgentRepository(session)
        self._provider_repo = ProviderRepository(session)
        self._lead_repo = LeadRepository(session)
        self._identity_repo = IdentityRepository(session)
        self._compliance = ComplianceService(session)
        self._telephony = TelephonyService(session, settings, gateway=self._gateway)

    async def _validate_trunk(
        self, organization_id: uuid.UUID, trunk_id: uuid.UUID | None
    ) -> TelephonyTrunk | None:
        if trunk_id is None:
            return None
        trunk = await self._provider_repo.get_trunk(organization_id, trunk_id)
        if not trunk or not trunk.is_active or trunk.direction not in {"outbound", "both"}:
            raise ValidationDomainError(
                "Selected telephony trunk is inactive or not outbound-enabled"
            )
        return trunk

    async def create_campaign(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        payload: CampaignCreate,
    ) -> CampaignDetailOut:
        agent = await self._agent_repo.get_agent(
            organization_id, payload.agent_id, with_active_version=True
        )
        if not agent or not agent.active_version:
            raise ValidationDomainError(
                "Campaign requires an active voice agent with a published version"
            )

        trunk = await self._validate_trunk(organization_id, payload.telephony_trunk_id)
        if payload.campaign_type == "promotional_140" and not payload.dlt_template_id:
            logger.info(
                "campaign.created_without_dlt_template",
                org_id=str(organization_id),
                name=payload.name,
            )

        initial_status = "scheduled" if payload.scheduled_start_at else "draft"
        campaign = Campaign(
            organization_id=organization_id,
            agent_id=agent.id,
            agent_version_id=agent.active_version.id,
            telephony_trunk_id=trunk.id if trunk else None,
            name=payload.name.strip(),
            objective=payload.objective.strip(),
            campaign_type=payload.campaign_type,
            dlt_template_id=payload.dlt_template_id,
            target_language=payload.target_language.strip(),
            status=initial_status,
            calling_hours_json=payload.calling_hours_json,
            scheduled_start_at=payload.scheduled_start_at,
            scheduled_end_at=payload.scheduled_end_at,
            max_attempts=payload.max_attempts,
            retry_interval_minutes=payload.retry_interval_minutes,
            concurrent_call_limit=payload.concurrent_call_limit,
            campaign_instructions=payload.campaign_instructions,
            qualification_criteria_json=payload.qualification_criteria_json,
            follow_up_strategy_json=payload.follow_up_strategy_json,
        )
        self._repo.add_campaign(campaign)
        await self._session.flush()

        if payload.lead_ids:
            leads = await self._lead_repo.list_leads_by_ids(organization_id, payload.lead_ids)
            for lead in leads:
                self._repo.add_campaign_lead(
                    CampaignLead(
                        organization_id=organization_id,
                        campaign_id=campaign.id,
                        lead_id=lead.id,
                        state="pending",
                        attempt_count=0,
                    )
                )

        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="campaign.create",
            resource_type="campaign",
            resource_id=str(campaign.id),
            metadata={"campaign_type": campaign.campaign_type, "enrolled": len(payload.lead_ids)},
        )
        await self._session.commit()
        return await self.get_campaign_detail(organization_id, campaign.id)

    async def list_campaigns(
        self,
        organization_id: uuid.UUID,
        *,
        status: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[CampaignOut], int, int]:
        items, total, total_pages = await self._repo.list_campaigns(
            organization_id, status=status, page=page, page_size=page_size
        )
        out: list[CampaignOut] = []
        for camp in items:
            counts = await self._repo.get_campaign_state_counts(organization_id, camp.id)
            serialized = CampaignOut.model_validate(camp)
            serialized.stats = _stats_from_counts(counts)
            out.append(serialized)
        return out, total, total_pages

    async def get_campaign_detail(
        self, organization_id: uuid.UUID, campaign_id: uuid.UUID
    ) -> CampaignDetailOut:
        campaign = await self._repo.get_campaign(organization_id, campaign_id)
        if not campaign:
            raise NotFoundError("Campaign not found")
        counts = await self._repo.get_campaign_state_counts(organization_id, campaign_id)
        agent = await self._agent_repo.get_agent(organization_id, campaign.agent_id)
        trunk = (
            await self._provider_repo.get_trunk(organization_id, campaign.telephony_trunk_id)
            if campaign.telephony_trunk_id
            else None
        )
        detail = CampaignDetailOut.model_validate(campaign)
        detail.stats = _stats_from_counts(counts)
        detail.agent_name = agent.name if agent else None
        detail.trunk_name = trunk.name if trunk else None
        return detail

    async def update_campaign(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        campaign_id: uuid.UUID,
        payload: CampaignUpdate,
    ) -> CampaignDetailOut:
        campaign = await self._repo.get_campaign(organization_id, campaign_id)
        if not campaign:
            raise NotFoundError("Campaign not found")
        if campaign.status in {"completed", "archived"}:
            raise ValidationDomainError(f"Cannot edit a campaign in '{campaign.status}' state")

        data = payload.model_dump(exclude_unset=True)
        if "telephony_trunk_id" in data:
            await self._validate_trunk(organization_id, data["telephony_trunk_id"])

        for field, value in data.items():
            setattr(campaign, field, value)

        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="campaign.update",
            resource_type="campaign",
            resource_id=str(campaign.id),
            metadata={"fields": sorted(data.keys())},
        )
        await self._session.commit()
        return await self.get_campaign_detail(organization_id, campaign.id)

    async def enroll_leads(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        campaign_id: uuid.UUID,
        payload: CampaignEnrollLeadsRequest,
    ) -> CampaignEnrollResultOut:
        campaign = await self._repo.get_campaign(organization_id, campaign_id)
        if not campaign:
            raise NotFoundError("Campaign not found")
        if campaign.status == "archived":
            raise ValidationDomainError("Cannot enroll leads into an archived campaign")

        if payload.lead_ids:
            leads = await self._lead_repo.list_leads_by_ids(organization_id, payload.lead_ids)
        else:
            leads, _, _ = await self._lead_repo.list_leads(
                organization_id, status=payload.status_filter, page=1, page_size=500
            )

        lead_ids = [lead.id for lead in leads]
        existing_ids = await self._repo.list_existing_enrolled_lead_ids(
            organization_id, campaign.id, lead_ids
        )
        enrolled_count = 0
        skipped_count = 0
        for lead in leads:
            if lead.id in existing_ids:
                skipped_count += 1
                continue
            self._repo.add_campaign_lead(
                CampaignLead(
                    organization_id=organization_id,
                    campaign_id=campaign.id,
                    lead_id=lead.id,
                    state="pending",
                    attempt_count=0,
                )
            )
            enrolled_count += 1

        if campaign.status == "completed" and enrolled_count > 0:
            campaign.status = "paused"

        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action="campaign.enroll_leads",
            resource_type="campaign",
            resource_id=str(campaign.id),
            metadata={"enrolled_count": enrolled_count, "skipped_existing": skipped_count},
        )
        await self._session.commit()
        return CampaignEnrollResultOut(
            campaign_id=campaign.id,
            enrolled_count=enrolled_count,
            skipped_existing_count=skipped_count,
        )

    async def list_campaign_leads(
        self,
        organization_id: uuid.UUID,
        campaign_id: uuid.UUID,
        *,
        state: str | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[CampaignLeadOut], int, int]:
        campaign = await self._repo.get_campaign(organization_id, campaign_id)
        if not campaign:
            raise NotFoundError("Campaign not found")
        rows, total, total_pages = await self._repo.list_campaign_leads(
            organization_id, campaign_id, state=state, page=page, page_size=page_size
        )
        items = [
            CampaignLeadOut(
                id=cl.id,
                campaign_id=cl.campaign_id,
                lead_id=cl.lead_id,
                lead_name=lead.full_name,
                lead_phone_e164=lead.phone_e164,
                lead_company=lead.company,
                lead_status=lead.status,
                state=cl.state,
                attempt_count=cl.attempt_count,
                next_attempt_at=cl.next_attempt_at,
                last_call_id=cl.last_call_id,
                last_call_status=last_call_status,
                updated_at=cl.updated_at,
            )
            for cl, lead, last_call_status in rows
        ]
        return items, total, total_pages

    async def _transition_status(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        campaign_id: uuid.UUID,
        allowed_from: set[str],
        target_status: str,
        action_name: str,
    ) -> CampaignDetailOut:
        campaign = await self._repo.get_campaign(organization_id, campaign_id)
        if not campaign:
            raise NotFoundError("Campaign not found")
        if campaign.status not in allowed_from:
            raise ValidationDomainError(
                f"Cannot transition campaign from '{campaign.status}' to '{target_status}'"
            )

        if target_status == "running":
            trunk = (
                await self._provider_repo.get_trunk(organization_id, campaign.telephony_trunk_id)
                if campaign.telephony_trunk_id
                else await self._provider_repo.get_default_outbound_trunk(organization_id)
            )
            if not trunk or not trunk.is_active or not trunk.livekit_trunk_id:
                raise ValidationDomainError(
                    "An active outbound SIP trunk synced with LiveKit is required "
                    "before running a campaign"
                )

        campaign.status = target_status
        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action=action_name,
            resource_type="campaign",
            resource_id=str(campaign.id),
            metadata={"status": target_status},
        )
        await self._session.commit()
        return await self.get_campaign_detail(organization_id, campaign.id)

    async def start_campaign(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        campaign_id: uuid.UUID,
    ) -> CampaignDetailOut:
        from app.services.background_jobs import enqueue_job, require_background_worker

        await require_background_worker(self._settings)
        result = await self._transition_status(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            campaign_id=campaign_id,
            allowed_from={"draft", "scheduled", "paused"},
            target_status="running",
            action_name="campaign.start",
        )
        await enqueue_job(
            self._settings,
            "dispatch_campaign_task",
            str(organization_id),
            str(campaign_id),
            job_id=f"campaign-start:{campaign_id}:{uuid.uuid4().hex}",
        )
        return result

    async def pause_campaign(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        campaign_id: uuid.UUID,
    ) -> CampaignDetailOut:
        return await self._transition_status(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            campaign_id=campaign_id,
            allowed_from={"running", "scheduled"},
            target_status="paused",
            action_name="campaign.pause",
        )

    async def resume_campaign(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        campaign_id: uuid.UUID,
    ) -> CampaignDetailOut:
        return await self._transition_status(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            campaign_id=campaign_id,
            allowed_from={"paused"},
            target_status="running",
            action_name="campaign.resume",
        )

    async def cancel_campaign(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        campaign_id: uuid.UUID,
    ) -> CampaignDetailOut:
        return await self._transition_status(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            campaign_id=campaign_id,
            allowed_from={"draft", "scheduled", "running", "paused", "completed"},
            target_status="archived",
            action_name="campaign.cancel",
        )

    async def dispatch_campaign_batch(
        self,
        *,
        organization_id: uuid.UUID,
        campaign_id: uuid.UUID,
        actor_user_id: uuid.UUID | None = None,
        max_calls: int | None = None,
        bypass_calling_hours: bool = False,
        now_utc: datetime | None = None,
    ) -> CampaignTickResultOut:
        """Compliance-gated, concurrency- and CPS-throttled campaign dialing tick."""
        now = _normalize_utc(now_utc) if now_utc else datetime.now(UTC)
        campaign = await self._repo.get_campaign(organization_id, campaign_id)
        if not campaign:
            raise NotFoundError("Campaign not found")
        if campaign.status != "running":
            raise ValidationDomainError(
                f"Campaign '{campaign.name}' must be in 'running' state "
                f"(current: {campaign.status})"
            )

        notes: list[str] = []
        if campaign.scheduled_start_at and _normalize_utc(campaign.scheduled_start_at) > now:
            return CampaignTickResultOut(
                campaign_id=campaign.id,
                campaign_status=campaign.status,
                dispatched_count=0,
                skipped_compliance_count=0,
                deferred_capacity_count=0,
                rescheduled_window_count=0,
                notes=["Campaign scheduled start time has not been reached yet"],
            )

        if campaign.scheduled_end_at and _normalize_utc(campaign.scheduled_end_at) <= now:
            campaign.status = "completed"
            await self._session.commit()
            return CampaignTickResultOut(
                campaign_id=campaign.id,
                campaign_status=campaign.status,
                dispatched_count=0,
                skipped_compliance_count=0,
                deferred_capacity_count=0,
                rescheduled_window_count=0,
                notes=["Campaign passed scheduled end window and was marked completed"],
            )

        trunk = (
            await self._provider_repo.get_trunk(organization_id, campaign.telephony_trunk_id)
            if campaign.telephony_trunk_id
            else await self._provider_repo.get_default_outbound_trunk(organization_id)
        )
        if not trunk or not trunk.is_active or not trunk.livekit_trunk_id:
            return CampaignTickResultOut(
                campaign_id=campaign.id,
                campaign_status=campaign.status,
                dispatched_count=0,
                skipped_compliance_count=0,
                deferred_capacity_count=1,
                rescheduled_window_count=0,
                notes=["No active synced outbound SIP trunk available"],
            )

        from app.repositories.call_repo import CallRepository

        call_repo = CallRepository(self._session)
        camp_active = await self._repo.count_active_calls_for_campaign(organization_id, campaign.id)
        trunk_active = await call_repo.count_active_calls_for_trunk(organization_id, trunk.id)
        recent_cps = await self._repo.count_recent_dispatches_for_trunk(
            organization_id, trunk.id, window_seconds=1
        )

        concurrency_slots = min(
            max(campaign.concurrent_call_limit - camp_active, 0),
            max(trunk.max_concurrent_calls - trunk_active, 0),
        )
        cps_slots = max(trunk.cps_limit - recent_cps, 0)
        budget = min(concurrency_slots, cps_slots)
        if max_calls is not None:
            budget = min(budget, max_calls)

        dispatched_ids: list[uuid.UUID] = []
        skipped_compliance = 0
        deferred_capacity = 0
        rescheduled_window = 0

        if budget <= 0:
            deferred_capacity = 1
            notes.append(
                "Capacity/CPS throttled "
                f"(camp_active={camp_active}/{campaign.concurrent_call_limit}, "
                f"trunk_active={trunk_active}/{trunk.max_concurrent_calls}, "
                f"cps_1s={recent_cps}/{trunk.cps_limit})"
            )
        else:
            # Fetch slightly more candidates than budget in case compliance filters skip leads
            due_items = await self._repo.list_due_campaign_leads(
                organization_id, campaign.id, now=now, limit=max(budget * 3, budget)
            )
            for cl, lead in due_items:
                claimed = await self._session.scalar(
                    select(CampaignLead)
                    .where(
                        CampaignLead.id == cl.id,
                        CampaignLead.organization_id == organization_id,
                        CampaignLead.state.in_(["pending", "retry_scheduled"]),
                    )
                    .with_for_update(skip_locked=True)
                    .execution_options(populate_existing=True)
                )
                if claimed is None:
                    continue
                cl = claimed
                if cl.attempt_count >= campaign.max_attempts:
                    cl.state = "failed"
                    continue

                next_attempt = cl.attempt_count + 1
                idempotency_key = f"camp-{campaign.id}-lead-{lead.id}-att-{next_attempt}"
                existing_job = await self._repo.get_call_job_by_idempotency_key(idempotency_key)
                if existing_job is not None and existing_job.status != "deferred":
                    continue

                compliance, _, _ = await self._compliance.evaluate_outbound_call(
                    organization_id=organization_id,
                    lead_id=lead.id,
                    telephony_trunk_id=trunk.id,
                    call_type=campaign.campaign_type,
                    calling_hours_json=campaign.calling_hours_json,
                    bypass_calling_hours=bypass_calling_hours,
                    now_utc=now,
                )
                if not compliance.allowed:
                    if compliance.is_suppressed:
                        cl.state = "opted_out"
                        skipped_compliance += 1
                    elif not compliance.trunk_available:
                        deferred_capacity += 1
                        notes.append("; ".join(compliance.reasons))
                        break
                    elif not compliance.within_calling_hours and (
                        compliance.has_valid_consent or campaign.campaign_type == "internal_test"
                    ):
                        cl.state = "retry_scheduled"
                        cl.next_attempt_at = now + timedelta(
                            minutes=campaign.retry_interval_minutes
                        )
                        rescheduled_window += 1
                    else:
                        cl.state = "skipped_compliance"
                        skipped_compliance += 1
                    continue

                if len(dispatched_ids) >= budget:
                    deferred_capacity += 1
                    break

                if existing_job is None:
                    job = CallJob(
                        organization_id=organization_id,
                        campaign_id=campaign.id,
                        campaign_lead_id=cl.id,
                        lead_id=lead.id,
                        idempotency_key=idempotency_key,
                        status="dispatching",
                        scheduled_for=now,
                    )
                    self._repo.add_call_job(job)
                else:
                    job = existing_job
                    job.status = "dispatching"
                    job.scheduled_for = now
                cl.state = "dialing"
                cl.attempt_count = next_attempt
                await self._session.commit()

                try:
                    call_out = await self._telephony.initiate_outbound_call(
                        organization_id=organization_id,
                        actor_user_id=actor_user_id,
                        payload=OutboundCallRequest(
                            agent_id=campaign.agent_id,
                            lead_id=lead.id,
                            telephony_trunk_id=trunk.id,
                            call_type=campaign.campaign_type,
                            calling_hours_json=campaign.calling_hours_json,
                            bypass_calling_hours=bypass_calling_hours,
                            language_override=campaign.target_language,
                            record_call=self._settings.sip_recording_enabled,
                        ),
                        campaign_id=campaign.id,
                        call_job_id=job.id,
                        campaign_instructions=campaign.campaign_instructions,
                    )
                    job.status = "dispatched"
                    job.dispatched_at = now
                    cl.attempt_count = next_attempt
                    cl.state = "dialing"
                    cl.last_call_id = call_out.call_session_id
                    cl.next_attempt_at = None
                    dispatched_ids.append(call_out.call_session_id)
                except ValidationDomainError as exc:
                    job.error_message = str(exc)
                    if exc.error_code == "dispatch_outcome_unknown":
                        job.status = "dispatch_unknown"
                        notes.append(
                            "Carrier outcome is unknown; this lead remains reserved for "
                            "reconciliation"
                        )
                        continue
                    job.status = "failed"
                    if "CPS" in str(exc) or "concurrency" in str(exc).lower():
                        job.status = "deferred"
                        cl.attempt_count -= 1
                        cl.state = "retry_scheduled"
                        cl.next_attempt_at = now + timedelta(seconds=1)
                        deferred_capacity += 1
                        notes.append(str(exc))
                        break
                    if cl.attempt_count >= campaign.max_attempts:
                        cl.state = "failed"
                    else:
                        cl.state = "retry_scheduled"
                        cl.next_attempt_at = now + timedelta(
                            minutes=campaign.retry_interval_minutes
                        )
                    notes.append(f"Dispatch failed for lead {lead.id}: {exc}")

        open_remaining = await self._repo.count_open_campaign_leads(organization_id, campaign.id)
        counts_now = await self._repo.get_campaign_state_counts(organization_id, campaign.id)
        if open_remaining == 0 and counts_now.get("total_leads", 0) > 0:
            campaign.status = "completed"
            notes.append("All enrolled campaign leads finalized; campaign marked completed")

        await self._session.commit()
        return CampaignTickResultOut(
            campaign_id=campaign.id,
            campaign_status=campaign.status,
            dispatched_count=len(dispatched_ids),
            skipped_compliance_count=skipped_compliance,
            deferred_capacity_count=deferred_capacity,
            rescheduled_window_count=rescheduled_window,
            dispatched_call_ids=dispatched_ids,
            notes=notes,
        )

    @staticmethod
    async def reconcile_call_to_campaign(
        session: AsyncSession,
        call_session: CallSession,
        *,
        is_voicemail_amd: bool = False,
        now_utc: datetime | None = None,
    ) -> None:
        """Update CampaignLead & CallJob state when a campaign call terminates."""
        if not call_session.campaign_id:
            return
        now = _normalize_utc(now_utc) if now_utc else datetime.now(UTC)

        campaign = (
            await session.execute(
                select(Campaign).where(
                    Campaign.id == call_session.campaign_id,
                    Campaign.organization_id == call_session.organization_id,
                )
            )
        ).scalar_one_or_none()
        if not campaign:
            return

        cl = (
            await session.execute(
                select(CampaignLead).where(
                    CampaignLead.organization_id == call_session.organization_id,
                    CampaignLead.campaign_id == campaign.id,
                    CampaignLead.last_call_id == call_session.id,
                )
            )
        ).scalar_one_or_none()
        if not cl:
            return

        if call_session.call_job_id:
            job = (
                await session.execute(select(CallJob).where(CallJob.id == call_session.call_job_id))
            ).scalar_one_or_none()
            if job:
                job.status = (
                    "completed" if call_session.status in {"completed", "transferred"} else "failed"
                )

        reason = (call_session.termination_reason or "").lower()
        if "opt_out" in reason:
            cl.state = "opted_out"
            cl.next_attempt_at = None
        elif is_voicemail_amd or "amd" in reason:
            if cl.attempt_count < campaign.max_attempts:
                cl.state = "retry_scheduled"
                cl.next_attempt_at = now + timedelta(minutes=campaign.retry_interval_minutes)
            else:
                cl.state = "voicemail_amd"
                cl.next_attempt_at = None
        elif call_session.status in {"completed", "transferred"}:
            cl.state = "completed"
            cl.next_attempt_at = None
        elif call_session.status in {"busy", "no_answer", "failed"}:
            if cl.attempt_count < campaign.max_attempts:
                cl.state = "retry_scheduled"
                cl.next_attempt_at = now + timedelta(minutes=campaign.retry_interval_minutes)
            else:
                cl.state = "failed"
                cl.next_attempt_at = None

        open_cnt = await CampaignRepository(session).count_open_campaign_leads(
            call_session.organization_id, campaign.id
        )
        if open_cnt == 0 and campaign.status == "running":
            campaign.status = "completed"

    async def run_all_running_campaigns_tick(self) -> list[dict[str, Any]]:
        """Iterate every running campaign across organizations (invoked by ARQ cron)."""
        running = await self._repo.list_running_campaigns()
        summaries: list[dict[str, Any]] = []
        for camp in running:
            try:
                res = await self.dispatch_campaign_batch(
                    organization_id=camp.organization_id,
                    campaign_id=camp.id,
                )
                summaries.append(res.model_dump(mode="json"))
            except Exception as exc:
                logger.warning(
                    "campaign.tick_error",
                    campaign_id=str(camp.id),
                    error=str(exc),
                )
        return summaries
