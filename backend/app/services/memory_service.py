from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import date
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.security import SecretCipher
from app.db.models.memory import (
    LeadMemoryDeal,
    LeadMemoryEpisodic,
    LeadMemoryProfile,
    LeadMemorySemantic,
)
from app.db.models.provider import ProviderConfiguration
from app.repositories.lead_repo import LeadRepository
from app.repositories.memory_repo import MemoryRepository
from app.services.knowledge_ingestion import (
    cosine_similarity,
    generate_embeddings,
    lexical_similarity,
)

logger = structlog.get_logger(__name__)


class MemoryService:
    """Enterprise 4-Tier Persistent Conversational Memory Service.

    Tiers:
      1. Profile: Stable preferences, communication constraints, identity facts.
      2. Semantic: Long-term learned knowledge and facts with hybrid vector search.
      3. Episodic: Chronological call logs, interaction summaries, commitments made.
      4. Deal: Commercial deal posture, qualification progress, blockers.
    """

    def __init__(self, session: AsyncSession, settings: Settings | None = None) -> None:
        self._session = session
        self._settings = settings or get_settings()
        self._repo = MemoryRepository(session)
        self._lead_repo = LeadRepository(session)
        self._cipher = SecretCipher(self._settings.encryption_key)

    async def _resolve_embedding_api_key(self, organization_id: uuid.UUID) -> str:
        stmt = (
            select(ProviderConfiguration)
            .where(
                ProviderConfiguration.organization_id == organization_id,
                ProviderConfiguration.category == "llm",
                ProviderConfiguration.provider_key == "openai",
                ProviderConfiguration.is_active.is_(True),
            )
            .order_by(ProviderConfiguration.is_default.desc())
        )
        provider = (await self._session.execute(stmt)).scalars().first()
        if provider:
            creds = self._cipher.decrypt_dict(provider.encrypted_credentials)
            return str(creds.get("api_key") or "").strip()
        return ""

    async def _embed_texts(
        self, organization_id: uuid.UUID, texts: list[str]
    ) -> list[float] | None:
        if not texts:
            return None
        api_key = await self._resolve_embedding_api_key(organization_id)
        vectors = await generate_embeddings(texts, api_key=api_key)
        return vectors[0]

    # -------------------------------------------------------------------------
    # Helper: Resolve Lead and Phone
    # -------------------------------------------------------------------------
    async def _resolve_identifiers(
        self,
        organization_id: uuid.UUID,
        lead_id: uuid.UUID | None = None,
        phone_e164: str | None = None,
    ) -> tuple[uuid.UUID | None, str | None]:
        if lead_id:
            lead = await self._lead_repo.get_lead(organization_id, lead_id)
            if not lead:
                raise ValueError("Lead is unavailable or erased")
            if phone_e164 and phone_e164 != lead.phone_e164:
                raise ValueError("Lead and phone identify different callers")
            phone_e164 = lead.phone_e164
        elif phone_e164:
            lead = await self._lead_repo.get_lead_by_phone(organization_id, phone_e164)
            if lead:
                lead_id = lead.id
        return lead_id, phone_e164

    # -------------------------------------------------------------------------
    # Tier 1: Profile Memory
    # -------------------------------------------------------------------------
    async def set_profile_fact(
        self,
        organization_id: uuid.UUID,
        key: str,
        value: str,
        *,
        category: str = "preference",
        confidence: float = 1.0,
        lead_id: uuid.UUID | None = None,
        phone_e164: str | None = None,
    ) -> LeadMemoryProfile:
        lead_id, phone_e164 = await self._resolve_identifiers(organization_id, lead_id, phone_e164)
        clean_key = key.strip().lower()

        existing = await self._repo.get_profile_fact(
            organization_id, clean_key, lead_id=lead_id, phone_e164=phone_e164
        )
        if existing:
            existing.value = value.strip()
            existing.category = category
            existing.confidence = confidence
            if phone_e164 and not existing.phone_e164:
                existing.phone_e164 = phone_e164
            if lead_id and not existing.lead_id:
                existing.lead_id = lead_id
            await self._session.flush()
            return existing

        fact = LeadMemoryProfile(
            id=uuid.uuid4(),
            organization_id=organization_id,
            lead_id=lead_id,
            phone_e164=phone_e164,
            key=clean_key,
            value=value.strip(),
            category=category,
            confidence=confidence,
        )
        self._repo.add_profile_fact(fact)
        await self._session.flush()
        return fact

    async def list_profile_facts(
        self,
        organization_id: uuid.UUID,
        *,
        lead_id: uuid.UUID | None = None,
        phone_e164: str | None = None,
    ) -> Sequence[LeadMemoryProfile]:
        lead_id, phone_e164 = await self._resolve_identifiers(organization_id, lead_id, phone_e164)
        return await self._repo.list_profile_facts(
            organization_id, lead_id=lead_id, phone_e164=phone_e164
        )

    async def delete_profile_fact(self, organization_id: uuid.UUID, profile_id: uuid.UUID) -> bool:
        deleted = await self._repo.delete_profile_fact(organization_id, profile_id)
        if deleted:
            await self._session.flush()
        return deleted

    # -------------------------------------------------------------------------
    # Tier 2: Semantic Memory
    # -------------------------------------------------------------------------
    async def add_semantic_fact(
        self,
        organization_id: uuid.UUID,
        content: str,
        *,
        category: str = "fact",
        confidence: float = 1.0,
        embedding: list[float] | None = None,
        lead_id: uuid.UUID | None = None,
        phone_e164: str | None = None,
        source_call_session_id: uuid.UUID | None = None,
    ) -> LeadMemorySemantic:
        lead_id, phone_e164 = await self._resolve_identifiers(organization_id, lead_id, phone_e164)
        clean_content = content.strip()
        resolved_embedding = (
            embedding
            if embedding is not None
            else await self._embed_texts(organization_id, [clean_content])
        )

        fact = LeadMemorySemantic(
            id=uuid.uuid4(),
            organization_id=organization_id,
            lead_id=lead_id,
            phone_e164=phone_e164,
            content=clean_content,
            embedding=resolved_embedding,
            category=category,
            confidence=confidence,
            source_call_session_id=source_call_session_id,
            is_active=True,
        )
        self._repo.add_semantic_fact(fact)
        await self._session.flush()
        return fact

    async def search_semantic_memory(
        self,
        organization_id: uuid.UUID,
        query: str,
        *,
        lead_id: uuid.UUID | None = None,
        phone_e164: str | None = None,
        query_embedding: list[float] | None = None,
        limit: int = 5,
        category: str | None = None,
    ) -> list[dict[str, Any]]:
        lead_id, phone_e164 = await self._resolve_identifiers(organization_id, lead_id, phone_e164)
        if not lead_id and not phone_e164:
            return []

        embedded_count = await self._repo.count_embedded_semantic_facts(
            organization_id, lead_id=lead_id, phone_e164=phone_e164, category=category
        )
        if query_embedding is None and embedded_count > 0:
            query_embedding = await self._embed_texts(organization_id, [query])

        is_postgres = (
            self._session.bind is not None and self._session.bind.dialect.name == "postgresql"
        )
        scored_by_id: dict[uuid.UUID, tuple[LeadMemorySemantic, float]] = {}

        if is_postgres and query_embedding is not None:
            pg_candidates = await self._repo.fetch_pgvector_semantic_candidates(
                organization_id,
                query_embedding,
                lead_id=lead_id,
                phone_e164=phone_e164,
                category=category,
                limit=max(limit * 4, 20),
            )
            for fact, sim_score in pg_candidates:
                lex_score = lexical_similarity(query, fact.content)
                blended = 0.60 * max(0.0, sim_score) + 0.40 * lex_score
                scored_by_id[fact.id] = (fact, blended)

        # Also score lexical candidates (or all rows on SQLite) so unembedded facts are recalled
        facts = await self._repo.list_semantic_facts(
            organization_id, lead_id=lead_id, phone_e164=phone_e164, category=category
        )
        for fact in facts:
            lex_score = lexical_similarity(query, fact.content)
            if query_embedding is not None and isinstance(fact.embedding, list):
                vec_score = cosine_similarity(query_embedding, list(map(float, fact.embedding)))
                final_score = vec_score * 0.60 + lex_score * 0.40
            else:
                final_score = lex_score

            prev = scored_by_id.get(fact.id)
            if prev is None or final_score > prev[1]:
                scored_by_id[fact.id] = (fact, final_score)

        ranked = sorted(scored_by_id.values(), key=lambda pair: pair[1], reverse=True)
        return [
            {
                "id": str(fact.id),
                "content": fact.content,
                "category": fact.category,
                "confidence": fact.confidence,
                "score": round(score, 4),
                "created_at": fact.created_at.isoformat() if fact.created_at else None,
            }
            for fact, score in ranked[:limit]
        ]

    async def list_semantic_facts(
        self,
        organization_id: uuid.UUID,
        *,
        lead_id: uuid.UUID | None = None,
        phone_e164: str | None = None,
        category: str | None = None,
    ) -> Sequence[LeadMemorySemantic]:
        lead_id, phone_e164 = await self._resolve_identifiers(organization_id, lead_id, phone_e164)
        return await self._repo.list_semantic_facts(
            organization_id, lead_id=lead_id, phone_e164=phone_e164, category=category
        )

    async def delete_semantic_fact(
        self, organization_id: uuid.UUID, semantic_id: uuid.UUID
    ) -> bool:
        deleted = await self._repo.delete_semantic_fact(organization_id, semantic_id)
        if deleted:
            await self._session.flush()
        return deleted

    # -------------------------------------------------------------------------
    # Tier 3: Episodic Memory
    # -------------------------------------------------------------------------
    async def record_episode(
        self,
        organization_id: uuid.UUID,
        call_session_id: uuid.UUID,
        episode_date: date,
        summary: str,
        *,
        call_duration_seconds: int = 0,
        customer_sentiment: str = "neutral",
        commitments_made: str | None = None,
        objections_logged: list[str] | None = None,
        next_action: str | None = None,
        lead_id: uuid.UUID | None = None,
        phone_e164: str | None = None,
    ) -> LeadMemoryEpisodic:
        lead_id, phone_e164 = await self._resolve_identifiers(organization_id, lead_id, phone_e164)

        existing = await self._repo.get_episodic_by_session(organization_id, call_session_id)
        if existing:
            existing.summary = summary
            existing.call_duration_seconds = call_duration_seconds
            existing.customer_sentiment = customer_sentiment
            existing.commitments_made = commitments_made
            existing.objections_logged = objections_logged or []
            existing.next_action = next_action
            await self._session.flush()
            return existing

        episode = LeadMemoryEpisodic(
            id=uuid.uuid4(),
            organization_id=organization_id,
            lead_id=lead_id,
            phone_e164=phone_e164,
            call_session_id=call_session_id,
            episode_date=episode_date,
            call_duration_seconds=call_duration_seconds,
            summary=summary,
            customer_sentiment=customer_sentiment,
            commitments_made=commitments_made,
            objections_logged=objections_logged or [],
            next_action=next_action,
        )
        self._repo.add_episodic_log(episode)
        await self._session.flush()
        return episode

    async def list_episodes(
        self,
        organization_id: uuid.UUID,
        *,
        lead_id: uuid.UUID | None = None,
        phone_e164: str | None = None,
        limit: int = 10,
    ) -> Sequence[LeadMemoryEpisodic]:
        lead_id, phone_e164 = await self._resolve_identifiers(organization_id, lead_id, phone_e164)
        return await self._repo.list_episodic_logs(
            organization_id, lead_id=lead_id, phone_e164=phone_e164, limit=limit
        )

    # -------------------------------------------------------------------------
    # Tier 4: Deal Memory
    # -------------------------------------------------------------------------
    async def get_or_create_deal(
        self,
        organization_id: uuid.UUID,
        lead_id: uuid.UUID,
        deal_name: str = "Primary Sales Opportunity",
    ) -> LeadMemoryDeal:
        existing = await self._repo.get_deal(organization_id, lead_id)
        if existing:
            return existing

        deal = LeadMemoryDeal(
            id=uuid.uuid4(),
            organization_id=organization_id,
            lead_id=lead_id,
            deal_name=deal_name,
            stage="discovery",
            goals=[],
            blockers=[],
            competitors_mentioned=[],
        )
        self._repo.add_deal(deal)
        await self._session.flush()
        return deal

    async def update_deal(
        self,
        organization_id: uuid.UUID,
        lead_id: uuid.UUID,
        *,
        deal_name: str | None = None,
        stage: str | None = None,
        goals: list[str] | None = None,
        blockers: list[str] | None = None,
        competitors_mentioned: list[str] | None = None,
    ) -> LeadMemoryDeal:
        deal = await self.get_or_create_deal(organization_id, lead_id)
        if deal_name is not None:
            deal.deal_name = deal_name
        if stage is not None:
            deal.stage = stage
        if goals is not None:
            deal.goals = goals
        if blockers is not None:
            deal.blockers = blockers
        if competitors_mentioned is not None:
            deal.competitors_mentioned = competitors_mentioned
        await self._session.flush()
        return deal

    # -------------------------------------------------------------------------
    # High-Performance Voice Prompt Hydration (< 300 tokens)
    # -------------------------------------------------------------------------
    async def build_caller_context(
        self,
        organization_id: uuid.UUID,
        *,
        lead_id: uuid.UUID | None = None,
        phone_e164: str | None = None,
        query: str | None = None,
    ) -> str:
        lead_id, phone_e164 = await self._resolve_identifiers(organization_id, lead_id, phone_e164)
        if not lead_id and not phone_e164:
            return ""

        sections: list[str] = []

        # 1. Profile facts
        profiles = await self._repo.list_profile_facts(
            organization_id, lead_id=lead_id, phone_e164=phone_e164
        )
        if profiles:
            p_items = [f"{p.key}: {p.value}" for p in profiles[:6]]
            sections.append(f"• Known Caller Profile: {'; '.join(p_items)}")

        # 2. Commercial deal progress
        if lead_id:
            deal = await self._repo.get_deal(organization_id, lead_id)
            if deal:
                deal_info = f"Stage: {deal.stage}"
                if deal.goals:
                    deal_info += f" | Goals: {', '.join(deal.goals[:3])}"
                if deal.blockers:
                    deal_info += f" | Blockers: {', '.join(deal.blockers[:2])}"
                sections.append(f"• Active Opportunity: {deal_info}")

        # 3. Recent call interaction history (last 2 episodes)
        episodes = await self._repo.list_episodic_logs(
            organization_id, lead_id=lead_id, phone_e164=phone_e164, limit=2
        )
        if episodes:
            ep_lines: list[str] = []
            for ep in episodes:
                ep_summary = (
                    f"[{ep.episode_date}] ({ep.customer_sentiment.capitalize()}) {ep.summary[:150]}"
                )
                if ep.commitments_made:
                    ep_summary += f" [Commitment: {ep.commitments_made[:80]}]"
                ep_lines.append(f"  - {ep_summary}")
            sections.append("• Prior Call History:\n" + "\n".join(ep_lines))

        # 4. Relevant Long-Term Semantic Knowledge
        if query:
            hits = await self.search_semantic_memory(
                organization_id, query, lead_id=lead_id, phone_e164=phone_e164, limit=3
            )
            top_hits = [h for h in hits if h["score"] > 0.15]
            if top_hits:
                k_lines = [f"  - {h['content']}" for h in top_hits]
                sections.append("• Recalled Knowledge:\n" + "\n".join(k_lines))
        else:
            facts = await self._repo.list_semantic_facts(
                organization_id, lead_id=lead_id, phone_e164=phone_e164
            )
            if facts:
                k_lines = [f"  - {f.content}" for f in facts[:3]]
                sections.append("• Recalled Knowledge:\n" + "\n".join(k_lines))

        if not sections:
            return ""

        return (
            "### PERSISTENT CALLER MEMORY (Context from previous interactions):\n"
            + "\n".join(sections)
            + "\n\nUse this memory naturally without sounding robotic. Do not re-ask questions "
            "they already answered."
        )
