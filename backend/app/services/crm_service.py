from __future__ import annotations

import logging
import uuid
from typing import Any
import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.call_repo import CallRepository
from app.repositories.identity_repo import IdentityRepository

logger = logging.getLogger(__name__)


class CRMIntegrationService:
    """Dispatches post-call webhooks and synchronized lead updates to external CRMs."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._call_repo = CallRepository(session)
        self._identity_repo = IdentityRepository(session)

    async def dispatch_post_call_event(
        self,
        *,
        organization_id: uuid.UUID,
        call_session_id: uuid.UUID,
        webhook_url: str | None = None,
    ) -> dict[str, Any]:
        """Compile complete call details, appointments, and qualification outcome for CRM ingestion."""
        call = await self._call_repo.get_call(organization_id, call_session_id)
        if not call:
            return {"status": "skipped", "reason": "call_not_found"}

        outcome = await self._call_repo.get_outcome(organization_id, call_session_id)
        qualification = await self._call_repo.get_qualification(organization_id, call_session_id)
        appointments, _, _ = await self._call_repo.list_appointments(
            organization_id, call_session_id=call_session_id, page=1, page_size=5
        )

        payload: dict[str, Any] = {
            "event": "voice_call.completed",
            "organization_id": str(organization_id),
            "call_session_id": str(call_session_id),
            "direction": call.direction,
            "status": call.status,
            "duration_seconds": call.duration_seconds,
            "current_stage": call.current_stage,
            "lead_id": str(call.lead_id) if call.lead_id else None,
            "phone_from": call.from_number,
            "phone_to": call.to_number,
            "outcome": {
                "outcome_type": outcome.outcome_type if outcome else "unknown",
                "sentiment": outcome.sentiment if outcome else None,
                "summary": outcome.summary if outcome else None,
                "objections": outcome.objections_json if outcome else [],
            },
            "qualification": {
                "is_qualified": qualification.is_qualified if qualification else False,
                "score": qualification.score if qualification else 0,
                "answers": qualification.answers_json if qualification else {},
            },
            "appointments": [
                {
                    "id": str(appt.id),
                    "title": appt.meeting_title,
                    "scheduled_start": appt.scheduled_start.isoformat(),
                    "scheduled_end": appt.scheduled_end.isoformat(),
                    "meeting_url": appt.meeting_url,
                    "status": appt.status,
                }
                for appt in appointments
            ],
        }

        # If a custom webhook URL is provided, deliver the CRM payload asynchronously
        if webhook_url and webhook_url.startswith("http"):
            try:
                async with httpx.AsyncClient(timeout=8.0) as client:
                    resp = await client.post(webhook_url, json=payload)
                    payload["crm_delivery_status"] = resp.status_code
            except Exception as exc:
                logger.warning(f"CRM webhook delivery failed for call {call_session_id}: {exc}")
                payload["crm_delivery_error"] = str(exc)

        self._identity_repo.add_audit_event(
            organization_id=organization_id,
            actor_user_id=None,
            action="crm.post_call_sync",
            resource_type="call_session",
            resource_id=str(call_session_id),
            metadata={"appointments_count": len(appointments)},
        )
        await self._session.commit()

        return payload
