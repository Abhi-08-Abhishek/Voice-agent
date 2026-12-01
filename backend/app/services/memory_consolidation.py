from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import desc, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from agent_core.prompts import MEMORY_EXTRACTION_SYSTEM_PROMPT
from app.core.config import Settings, get_settings
from app.core.exceptions import ValidationDomainError
from app.db.models.call import CallSession, ToolExecution
from app.db.models.crm import Lead
from app.repositories.call_repo import CallRepository
from app.services.llm_client import invoke_llm_chat, resolve_org_llm_credentials
from app.services.memory_service import MemoryService

logger = structlog.get_logger(__name__)
_VALID_SENTIMENTS = {"positive", "neutral", "negative"}
_VALID_PROFILE_CATS = {"preference", "constraint", "identity", "qualification"}
_VALID_SEMANTIC_CATS = {"fact", "objection", "requirement", "decision"}
_VALID_DEAL_STAGES = {
    "discovery",
    "qualified",
    "demo_scheduled",
    "negotiation",
    "closed_won",
    "lost",
}


def _parse_extraction_json(raw: str) -> dict[str, Any]:
    cleaned = raw.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ValidationDomainError(f"LLM memory extractor returned invalid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValidationDomainError("LLM memory extractor did not return a JSON object")
    return parsed


class MemoryConsolidationWorker:
    """LLM-powered 4-tier memory consolidation worker for voice and web chat sessions."""

    def __init__(self, session: AsyncSession, settings: Settings | None = None) -> None:
        self._session = session
        self._settings = settings or get_settings()
        self._memory_service = MemoryService(session, self._settings)
        self._call_repo = CallRepository(session)

    async def _extract_structured_memory(
        self,
        *,
        organization_id: uuid.UUID,
        conversation_text: str,
        agent_version_id: uuid.UUID,
    ) -> dict[str, Any]:
        from app.db.models.agent import AgentVersion

        version = await self._session.get(AgentVersion, agent_version_id)
        if version is None or version.organization_id != organization_id:
            raise ValidationDomainError("The call's agent version is unavailable")
        provider_key, api_key, text_model = await resolve_org_llm_credentials(
            self._session,
            self._settings,
            organization_id=organization_id,
            provider_id=version.llm_provider_id,
            provider_key=version.llm_provider_key,
        )
        model = text_model if version.engine_mode == "realtime_multimodal" else version.llm_model
        raw = await invoke_llm_chat(
            provider_key=provider_key,
            api_key=api_key,
            model=model,
            temperature=0.1,
            messages=[
                {"role": "system", "content": MEMORY_EXTRACTION_SYSTEM_PROMPT},
                {"role": "user", "content": f"Conversation:\n{conversation_text}"},
            ],
            max_tokens=700,
            json_mode=True,
        )
        return _parse_extraction_json(raw)

    async def _persist_extracted_tiers(
        self,
        *,
        organization_id: uuid.UUID,
        extracted: dict[str, Any],
        lead_id: uuid.UUID | None,
        phone_e164: str | None,
        source_call_session_id: uuid.UUID | None,
    ) -> dict[str, Any]:
        saved_profiles: list[str] = []
        saved_semantics: list[str] = []

        # Tier 1: Profile preferences/traits
        for item in extracted.get("profile_facts") or []:
            if not isinstance(item, dict):
                continue
            key = str(item.get("key") or "").strip()[:100]
            val = str(item.get("value") or "").strip()
            cat = str(item.get("category") or "preference").strip().lower()
            if cat not in _VALID_PROFILE_CATS:
                cat = "preference"
            if key and val and (lead_id or phone_e164):
                await self._memory_service.set_profile_fact(
                    organization_id,
                    key,
                    val,
                    category=cat,
                    confidence=0.9,
                    lead_id=lead_id,
                    phone_e164=phone_e164,
                )
                saved_profiles.append(f"{key}={val}")

        # Tier 2: Semantic facts (pgvector auto-embedded & deduplicated)
        for item in extracted.get("semantic_facts") or []:
            if not isinstance(item, dict):
                continue
            content = str(item.get("content") or "").strip()
            cat = str(item.get("category") or "fact").strip().lower()
            if cat not in _VALID_SEMANTIC_CATS:
                cat = "fact"
            if not content or not (lead_id or phone_e164):
                continue

            existing = await self._memory_service.search_semantic_memory(
                organization_id,
                content,
                lead_id=lead_id,
                phone_e164=phone_e164,
                limit=1,
            )
            if existing and existing[0]["score"] > 0.80:
                continue

            await self._memory_service.add_semantic_fact(
                organization_id,
                content=content,
                category=cat,
                confidence=0.9,
                lead_id=lead_id,
                phone_e164=phone_e164,
                source_call_session_id=source_call_session_id,
            )
            saved_semantics.append(content)

        # Tier 4: Commercial deal progress (only when linked to a Lead)
        deal_info = extracted.get("deal")
        if lead_id and isinstance(deal_info, dict):
            raw_stage = str(deal_info.get("stage") or "").strip().lower()
            stage = raw_stage if raw_stage in _VALID_DEAL_STAGES else None
            goals = [str(x).strip() for x in (deal_info.get("goals") or []) if str(x).strip()]
            blockers = [str(x).strip() for x in (deal_info.get("blockers") or []) if str(x).strip()]
            competitors = [
                str(x).strip() for x in (deal_info.get("competitors") or []) if str(x).strip()
            ]
            if stage or goals or blockers or competitors:
                await self._memory_service.update_deal(
                    organization_id,
                    lead_id,
                    stage=stage,
                    goals=goals or None,
                    blockers=blockers or None,
                    competitors_mentioned=competitors or None,
                )

        return {"profiles": saved_profiles, "semantics": saved_semantics}

    async def consolidate_completed_call(
        self,
        organization_id: uuid.UUID,
        call_session_id: uuid.UUID,
    ) -> dict[str, Any]:
        """Extract Tier 1-4 memories from session transcripts using the configured LLM."""
        call = await self._call_repo.get_call(organization_id, call_session_id)
        if not call:
            return {"success": False, "error": "Session not found"}

        if call.status not in {"completed", "transferred"} or call.termination_reason in {
            "data_erased",
            "data_expired",
        }:
            return {"success": False, "reason": "session_not_eligible"}
        if not call.lead_id:
            return {"success": False, "reason": "verified_lead_required"}
        lock_key = int.from_bytes(call_session_id.bytes[:8], "big", signed=True)
        if not await self._session.scalar(
            text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": lock_key}
        ):
            return {"success": False, "reason": "already_running"}
        marker = await self._session.scalar(
            select(ToolExecution).where(
                ToolExecution.organization_id == organization_id,
                ToolExecution.idempotency_key == f"memory:{call_session_id}",
                ToolExecution.status == "success",
            )
        )
        if marker:
            return {"success": True, "reason": "already_consolidated"}
        transcripts = await self._call_repo.list_transcripts(organization_id, call_session_id)
        if not transcripts:
            return {"success": True, "episodes_analyzed": 0, "new_facts_extracted": 0}

        dialogue = "\n".join(
            f"{'Customer' if t.speaker in ('caller', 'customer') else 'Agent'}: {t.text}"
            for t in transcripts[-40:]
        )
        extracted = await self._extract_structured_memory(
            organization_id=organization_id,
            conversation_text=dialogue,
            agent_version_id=call.agent_version_id,
        )

        lead = await self._session.scalar(
            select(Lead)
            .where(
                Lead.id == call.lead_id,
                Lead.organization_id == organization_id,
                Lead.deleted_at.is_(None),
            )
            .with_for_update()
        )
        await self._session.refresh(call)
        if lead is None or call.termination_reason in {"data_erased", "data_expired"}:
            return {"success": False, "reason": "lead_erased"}
        caller_phone = call.to_number if call.direction == "outbound" else call.from_number
        episode_date = call.started_at.date() if call.started_at else datetime.now(UTC).date()
        raw_sentiment = str(extracted.get("sentiment") or "").strip().lower()
        if raw_sentiment not in _VALID_SENTIMENTS:
            raise ValidationDomainError("Memory extractor returned invalid sentiment")
        sentiment = raw_sentiment
        summary = str(extracted.get("summary") or "").strip()
        if not summary:
            raise ValidationDomainError("Memory extractor returned an empty summary")
        objections = [str(x).strip() for x in (extracted.get("objections") or []) if str(x).strip()]
        commitments = str(extracted.get("commitments") or "").strip() or None
        next_action = str(extracted.get("next_action") or "").strip() or None

        # Tier 3: Episodic summary
        episode = await self._memory_service.record_episode(
            organization_id=organization_id,
            call_session_id=call_session_id,
            episode_date=episode_date,
            summary=summary,
            call_duration_seconds=int(call.duration_seconds or 0),
            customer_sentiment=sentiment,
            commitments_made=commitments,
            objections_logged=objections,
            next_action=next_action,
            lead_id=call.lead_id,
            phone_e164=caller_phone,
        )

        tier_stats = await self._persist_extracted_tiers(
            organization_id=organization_id,
            extracted=extracted,
            lead_id=call.lead_id,
            phone_e164=caller_phone,
            source_call_session_id=call_session_id,
        )

        self._session.add(
            ToolExecution(
                organization_id=organization_id,
                call_session_id=call_session_id,
                tool_name="memory_consolidation",
                provider_type="internal",
                idempotency_key=f"memory:{call_session_id}",
                arguments_json={},
                result_json={"episode_id": str(episode.id)},
                status="success",
                latency_ms=0,
            )
        )
        logger.info(
            "memory.llm_consolidation_complete",
            organization_id=str(organization_id),
            call_session_id=str(call_session_id),
            profiles=len(tier_stats["profiles"]),
            semantics=len(tier_stats["semantics"]),
        )
        return {
            "success": True,
            "episode_id": str(episode.id),
            "new_facts_extracted": len(tier_stats["semantics"]),
            "extracted_facts": tier_stats["semantics"],
            "profiles_updated": tier_stats["profiles"],
        }

    async def consolidate_caller_memory(
        self,
        organization_id: uuid.UUID,
        *,
        lead_id: uuid.UUID | None = None,
        phone_e164: str | None = None,
    ) -> dict[str, Any]:
        """Consolidate recent caller sessions and transcripts into durable Tier 1-4 memories."""
        conditions = [CallSession.organization_id == organization_id]
        if lead_id and phone_e164:
            conditions.append(
                or_(CallSession.lead_id == lead_id, CallSession.from_number == phone_e164)
            )
        elif lead_id:
            conditions.append(CallSession.lead_id == lead_id)
        elif phone_e164:
            conditions.append(CallSession.from_number == phone_e164)
        else:
            return {
                "success": True,
                "episodes_analyzed": 0,
                "new_facts_extracted": 0,
                "extracted_facts": [],
            }

        sessions = (
            (
                await self._session.execute(
                    select(CallSession)
                    .where(*conditions)
                    .order_by(desc(CallSession.started_at))
                    .limit(5)
                )
            )
            .scalars()
            .all()
        )

        if not sessions:
            return {
                "success": True,
                "episodes_analyzed": 0,
                "new_facts_extracted": 0,
                "extracted_facts": [],
            }

        all_extracted: list[str] = []
        analyzed = 0
        for sess in sessions:
            res = await self.consolidate_completed_call(organization_id, sess.id)
            if res.get("success") and res.get("episode_id"):
                analyzed += 1
                all_extracted.extend(res.get("extracted_facts") or [])

        return {
            "success": True,
            "episodes_analyzed": analyzed,
            "new_facts_extracted": len(all_extracted),
            "extracted_facts": all_extracted,
        }


async def schedule_call_consolidation(
    organization_id: uuid.UUID, call_session_id: uuid.UUID, settings: Settings
) -> None:
    from app.services.background_jobs import enqueue_job

    await enqueue_job(
        settings,
        "consolidate_session_memory",
        str(organization_id),
        str(call_session_id),
        job_id=f"consolidate_session_memory:{call_session_id}",
    )
