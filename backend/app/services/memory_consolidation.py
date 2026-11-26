from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.call import CallOutcome, CallSession, TranscriptSegment
from app.db.models.crm import Lead
from app.db.models.memory import LeadMemoryEpisodic
from app.repositories.call_repo import CallRepository
from app.repositories.lead_repo import LeadRepository
from app.repositories.memory_repo import MemoryRepository
from app.services.memory_service import MemoryService

logger = structlog.get_logger(__name__)


class MemoryConsolidationWorker:
    """Proactive background 'Dreaming' consolidation worker for Voice Sales Agents.
    
    Consolidates call episodes and dialogue transcripts into durable Tier 2 semantic facts
    and Tier 1 caller profile preferences, preventing contradictory or duplicate memory.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._memory_service = MemoryService(session)
        self._memory_repo = MemoryRepository(session)
        self._call_repo = CallRepository(session)
        self._lead_repo = LeadRepository(session)

    async def consolidate_completed_call(
        self,
        organization_id: uuid.UUID,
        call_session_id: uuid.UUID,
    ) -> dict[str, Any]:
        """Triggered at post-call wrap-up: records episode and extracts durable facts."""
        call = await self._call_repo.get_call(organization_id, call_session_id)
        if not call:
            return {"success": False, "error": "Call session not found"}

        transcripts = await self._call_repo.list_transcripts(organization_id, call_session_id)
        outcome = (
            await self._session.execute(
                select(CallOutcome).where(CallOutcome.call_session_id == call_session_id)
            )
        ).scalar_one_or_none()

        # Build episode summary
        duration = int(call.call_duration_seconds or 0)
        summary = outcome.summary if outcome and outcome.summary else (
            f"Voice call completed ({duration}s)." if transcripts else "Call ended with no customer speech."
        )
        sentiment = outcome.sentiment if outcome and outcome.sentiment else "neutral"
        next_action = outcome.next_step if outcome and outcome.next_step else None

        # Extract objections and commitments from dialogue
        objections: list[str] = []
        commitments: list[str] = []
        for t in transcripts:
            txt = t.text.lower()
            if t.speaker == "customer":
                if any(w in txt for w in ["expensive", "price", "budget", "cost"]):
                    if "Pricing sensitivity" not in objections:
                        objections.append("Pricing sensitivity")
                if any(w in txt for w in ["busy", "call later", "no time", "next week"]):
                    if "Timing constraint" not in objections:
                        objections.append("Timing constraint")
                if any(w in txt for w in ["already use", "competitor", "vendor"]):
                    if "Existing competitor in place" not in objections:
                        objections.append("Existing competitor in place")
            elif t.speaker == "agent":
                if any(w in txt for w in ["send", "email", "calendar", "invite", "follow up"]):
                    commitments.append(t.text[:120])

        commitment_str = "; ".join(commitments[:2]) if commitments else None

        episode_date = call.started_at.date() if call.started_at else datetime.now(UTC).date()

        # Record Tier 3 Episode
        episode = await self._memory_service.record_episode(
            organization_id=organization_id,
            call_session_id=call_session_id,
            episode_date=episode_date,
            summary=summary,
            call_duration_seconds=duration,
            customer_sentiment=sentiment,
            commitments_made=commitment_str,
            objections_logged=objections,
            next_action=next_action,
            lead_id=call.lead_id,
            phone_e164=call.caller_phone_e164,
        )

        # Consolidate into Tier 1 & Tier 2
        consolidation_result = await self.consolidate_caller_memory(
            organization_id=organization_id,
            lead_id=call.lead_id,
            phone_e164=call.caller_phone_e164,
        )

        return {
            "success": True,
            "episode_id": str(episode.id),
            "consolidation": consolidation_result,
        }

    async def consolidate_caller_memory(
        self,
        organization_id: uuid.UUID,
        *,
        lead_id: uuid.UUID | None = None,
        phone_e164: str | None = None,
    ) -> dict[str, Any]:
        """Consolidates caller interaction history into durable semantic knowledge."""
        episodes = await self._memory_service.list_episodes(
            organization_id, lead_id=lead_id, phone_e164=phone_e164, limit=10
        )
        if not episodes:
            return {
                "success": True,
                "episodes_analyzed": 0,
                "new_facts_extracted": 0,
                "extracted_facts": [],
            }

        extracted_facts: list[str] = []

        # Heuristic and pattern-based fact extraction across episodes
        for ep in episodes:
            if ep.commitments_made:
                fact = f"Agent commitment on {ep.episode_date}: {ep.commitments_made}"
                extracted_facts.append(fact)
            if ep.objections_logged:
                fact = f"Customer concerns raised: {', '.join(ep.objections_logged)}"
                extracted_facts.append(fact)
            if ep.customer_sentiment == "positive" and "demo" in ep.summary.lower():
                extracted_facts.append(f"Customer agreed to product demo ({ep.episode_date})")

        # Save extracted facts into Tier 2 with deduplication
        new_facts_saved: list[str] = []
        for fact_text in extracted_facts:
            # Check for existing duplicate
            existing = await self._memory_service.search_semantic_memory(
                organization_id,
                fact_text,
                lead_id=lead_id,
                phone_e164=phone_e164,
                limit=1,
            )
            if existing and existing[0]["score"] > 0.80:
                continue  # Already recorded

            await self._memory_service.add_semantic_fact(
                organization_id,
                content=fact_text,
                category="fact",
                confidence=0.95,
                lead_id=lead_id,
                phone_e164=phone_e164,
            )
            new_facts_saved.append(fact_text)

        logger.info(
            "memory_consolidation_complete",
            organization_id=str(organization_id),
            episodes_analyzed=len(episodes),
            new_facts_count=len(new_facts_saved),
        )

        return {
            "success": True,
            "episodes_analyzed": len(episodes),
            "new_facts_extracted": len(new_facts_saved),
            "extracted_facts": new_facts_saved,
        }
