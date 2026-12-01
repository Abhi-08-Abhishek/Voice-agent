from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from agent_core.embeddings import (
    fetch_openai_embeddings,
)
from voice_worker.config import WorkerSettings
from voice_worker.loader import KnowledgeLinkProfile

logger = structlog.get_logger(__name__)


@dataclass(slots=True)
class RetrievedChunk:
    knowledge_source_id: uuid.UUID
    source_name: str
    filename: str
    content: str
    score: float


class KnowledgeRetriever:
    """Voice access to shared tenant-scoped knowledge retrieval and FAQ caching."""

    def __init__(
        self,
        *,
        settings: WorkerSettings,
        organization_id: uuid.UUID,
        agent_id: uuid.UUID,
        knowledge_links: list[KnowledgeLinkProfile],
        embedding_api_key: str = "",
        engine: AsyncEngine | None = None,
    ) -> None:
        self._settings = settings
        self._organization_id = organization_id
        self._agent_id = agent_id
        self._links = knowledge_links
        self._embedding_api_key = embedding_api_key.strip()
        self._engine = engine or create_async_engine(settings.database_url)
        self._owns_engine = engine is None
        self._factory = async_sessionmaker(
            bind=self._engine, class_=AsyncSession, expire_on_commit=False
        )

    async def search(
        self, query: str, *, max_results: int | None = None
    ) -> tuple[list[RetrievedChunk], int, str]:
        from app.core.config import get_settings
        from app.services.knowledge_service import KnowledgeService

        if not query.strip() or not self._links:
            return [], 0, "none"
        names = {link.knowledge_source_id: link.knowledge_source_name for link in self._links}
        async with self._factory() as session:
            result = await KnowledgeService(session, get_settings()).search_agent_knowledge(
                organization_id=self._organization_id,
                agent_id=self._agent_id,
                query=query,
                top_k=max_results or sum(link.top_k for link in self._links),
            )
        chunks = [
            RetrievedChunk(
                knowledge_source_id=item.knowledge_source_id,
                source_name=names.get(item.knowledge_source_id, str(item.knowledge_source_id)),
                filename=item.filename,
                content=item.content,
                score=item.score,
            )
            for item in result.matches
        ]
        for item in result.graph_matches:
            source_id = uuid.UUID(item.source_id)
            details = [f"{item.name}: {item.summary}"]
            if item.price is not None:
                details.append(f"Price: {item.currency or ''}{item.price}")
            if item.in_stock is not None:
                details.append("In stock" if item.in_stock else "Out of stock")
            if item.relations:
                details.append(
                    "Related: "
                    + "; ".join(
                        f"{rel.relation}: {rel.name or rel.entity_key}" for rel in item.relations
                    )
                )
            if item.action_url:
                details.append(f"Link: {item.action_url}")
            chunks.append(
                RetrievedChunk(
                    knowledge_source_id=source_id,
                    source_name=names.get(source_id, item.source_id),
                    filename=item.entity_key,
                    content=" | ".join(details),
                    score=item.score,
                )
            )
        chunks.sort(key=lambda item: item.score, reverse=True)
        return chunks[:max_results] if max_results else chunks, result.rag_ms, result.retrieval_mode

    async def lookup_faq_cache(
        self,
        *,
        agent_version_id: uuid.UUID,
        query: str,
        threshold: float = 0.92,
        timeout_sec: float = 0.35,
    ) -> str | None:
        """Return a version-scoped semantically matched FAQ reply when similarity >= threshold."""
        if not self._links or not self._embedding_api_key or not query.strip():
            return None

        emb_model = self._links[0].embedding_model
        try:
            vecs = await fetch_openai_embeddings(
                [query.strip()],
                api_key=self._embedding_api_key,
                model=emb_model,
                timeout_sec=timeout_sec,
            )
        except Exception:
            return None

        q_vec = vecs[0] if vecs else None
        if not q_vec:
            return None

        matched_id: str | None = None
        matched_answer: str | None = None
        best_score = 0.0

        async with self._factory() as session:
            vec_literal = "[" + ",".join(f"{v:.8f}" for v in q_vec) + "]"
            row = (
                (
                    await session.execute(
                        text(
                            "SELECT id, answer_text, 1 - (question_embedding <=> "
                            "CAST(:qvec AS vector)) AS sim "
                            "FROM faq_cache_entries "
                            "WHERE organization_id = :org_id AND agent_version_id = :ver_id "
                            "AND question_embedding IS NOT NULL "
                            "ORDER BY question_embedding <=> CAST(:qvec AS vector) ASC LIMIT 1"
                        ),
                        {
                            "qvec": vec_literal,
                            "org_id": str(self._organization_id),
                            "ver_id": str(agent_version_id),
                        },
                    )
                )
                .mappings()
                .first()
            )
            if row and float(row["sim"] or 0.0) >= threshold:
                matched_id = str(row["id"])
                matched_answer = str(row["answer_text"])
                best_score = float(row["sim"])
            if matched_id and matched_answer:
                now = datetime.now(UTC)
                await session.execute(
                    text(
                        "UPDATE faq_cache_entries "
                        "SET hit_count = hit_count + 1, last_hit_at = :now, updated_at = :now "
                        "WHERE id = :eid"
                    ),
                    {"eid": matched_id, "now": now},
                )
                await session.commit()
                logger.info(
                    "knowledge.faq_cache_hit",
                    agent_version_id=str(agent_version_id),
                    similarity=round(best_score, 4),
                )
                return matched_answer

        return None

    async def store_faq_cache(
        self,
        *,
        agent_version_id: uuid.UUID,
        question: str,
        answer: str,
    ) -> None:
        """Persist a verified KB-backed FAQ response scoped to an immutable agent_version_id."""
        cleaned_q = question.strip()
        cleaned_a = answer.strip()
        if not self._links or not self._embedding_api_key or not cleaned_q or not cleaned_a:
            return

        emb_model = self._links[0].embedding_model
        try:
            vecs = await fetch_openai_embeddings(
                [cleaned_q],
                api_key=self._embedding_api_key,
                model=emb_model,
                timeout_sec=2.0,
            )
        except Exception:
            return

        q_vec = vecs[0] if vecs else None
        if not q_vec:
            return

        now = datetime.now(UTC)
        vec_literal = "[" + ",".join(f"{v:.8f}" for v in q_vec) + "]"

        async with self._factory() as session:
            existing_id: str | None = None
            row = (
                (
                    await session.execute(
                        text(
                            "SELECT id, 1 - (question_embedding <=> CAST(:qvec AS vector)) "
                            "AS sim "
                            "FROM faq_cache_entries "
                            "WHERE organization_id = :org_id AND agent_version_id = :ver_id "
                            "AND question_embedding IS NOT NULL "
                            "ORDER BY question_embedding <=> CAST(:qvec AS vector) ASC LIMIT 1"
                        ),
                        {
                            "qvec": vec_literal,
                            "org_id": str(self._organization_id),
                            "ver_id": str(agent_version_id),
                        },
                    )
                )
                .mappings()
                .first()
            )
            if row and float(row["sim"] or 0.0) >= 0.96:
                existing_id = str(row["id"])
            if existing_id:
                await session.execute(
                    text(
                        "UPDATE faq_cache_entries SET answer_text = :ans, updated_at = :now "
                        "WHERE id = :eid"
                    ),
                    {"ans": cleaned_a, "now": now, "eid": existing_id},
                )
            else:
                emb_param = vec_literal
                cast_expr = "CAST(:emb AS vector)"
                await session.execute(
                    text(
                        "INSERT INTO faq_cache_entries "
                        "(id, organization_id, agent_version_id, canonical_question, "
                        "question_embedding, answer_text, hit_count, created_at, updated_at) "
                        f"VALUES (:id, :org_id, :ver_id, :q, {cast_expr}, :ans, 0, :now, :now)"
                    ),
                    {
                        "id": str(uuid.uuid4()),
                        "org_id": str(self._organization_id),
                        "ver_id": str(agent_version_id),
                        "q": cleaned_q[:1000],
                        "emb": emb_param,
                        "ans": cleaned_a[:2000],
                        "now": now,
                    },
                )
            await session.commit()

    async def close(self) -> None:
        if self._owns_engine:
            await self._engine.dispose()
