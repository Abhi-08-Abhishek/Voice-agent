from __future__ import annotations

import json
import math
import re
import time
import uuid
from dataclasses import dataclass
from typing import Any

import httpx
import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import WorkerSettings
from app.loader import KnowledgeLinkProfile

logger = structlog.get_logger(__name__)
_TOKEN_RE = re.compile(r"[A-Za-z0-9\u0900-\u097F]+")


@dataclass(slots=True)
class RetrievedChunk:
    knowledge_source_id: uuid.UUID
    source_name: str
    filename: str
    content: str
    score: float


def _lexical_similarity(query: str, content: str) -> float:
    q_tokens = {t.lower() for t in _TOKEN_RE.findall(query)}
    if not q_tokens:
        return 0.0
    c_tokens = {t.lower() for t in _TOKEN_RE.findall(content)}
    if not c_tokens:
        return 0.0
    overlap = len(q_tokens & c_tokens) / len(q_tokens)
    phrase_bonus = 0.2 if query.strip().lower() in content.lower() else 0.0
    return min(1.0, overlap * 0.85 + phrase_bonus)


def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b, strict=False))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return max(0.0, min(1.0, dot / (norm_a * norm_b)))


def _parse_embedding(raw: Any) -> list[float] | None:
    if raw is None:
        return None
    if isinstance(raw, list):
        return [float(x) for x in raw]
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return [float(x) for x in parsed]
        except json.JSONDecodeError:
            return None
    return None


class KnowledgeRetriever:
    """Low-latency (<150ms budget) hybrid pgvector + lexical retriever scoped per tenant."""

    def __init__(
        self,
        *,
        settings: WorkerSettings,
        organization_id: uuid.UUID,
        knowledge_links: list[KnowledgeLinkProfile],
        embedding_api_key: str = "",
        engine: AsyncEngine | None = None,
    ) -> None:
        self._settings = settings
        self._organization_id = organization_id
        self._links = knowledge_links
        self._embedding_api_key = embedding_api_key.strip()
        self._engine = engine or create_async_engine(settings.database_url)
        self._owns_engine = engine is None
        self._factory = async_sessionmaker(
            bind=self._engine, class_=AsyncSession, expire_on_commit=False
        )

    async def _embed_query(self, query: str, model: str) -> list[float] | None:
        if not self._embedding_api_key:
            return None
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                resp = await client.post(
                    "https://api.openai.com/v1/embeddings",
                    headers={
                        "Authorization": f"Bearer {self._embedding_api_key}",
                        "Content-Type": "application/json",
                    },
                    json={"input": [query], "model": model},
                )
            if resp.status_code != 200:
                return None
            data = resp.json().get("data", [])
            if not data:
                return None
            return [float(x) for x in data[0]["embedding"]]
        except Exception:
            return None

    async def search(
        self, query: str, *, max_results: int | None = None
    ) -> tuple[list[RetrievedChunk], int, str]:
        started = time.perf_counter()
        if not self._links or not query.strip():
            return [], 0, "none"

        is_pg = self._engine.dialect.name == "postgresql"
        embedding_cache: dict[str, list[float] | None] = {}
        collected: list[RetrievedChunk] = []
        used_dense = False

        async with self._factory() as session:
            for link in self._links:
                has_embedded = (
                    await session.execute(
                        text(
                            "SELECT 1 FROM knowledge_chunks "
                            "WHERE organization_id = :org_id "
                            "AND knowledge_source_id = :sid "
                            "AND embedding IS NOT NULL LIMIT 1"
                        ),
                        {
                            "org_id": str(self._organization_id),
                            "sid": str(link.knowledge_source_id),
                        },
                    )
                ).first()

                q_vec: list[float] | None = None
                if has_embedded and self._embedding_api_key:
                    if link.embedding_model not in embedding_cache:
                        embedding_cache[link.embedding_model] = await self._embed_query(
                            query, link.embedding_model
                        )
                    q_vec = embedding_cache[link.embedding_model]

                link_matches: dict[str, RetrievedChunk] = {}

                if is_pg and q_vec is not None:
                    used_dense = True
                    vec_literal = "[" + ",".join(f"{v:.8f}" for v in q_vec) + "]"
                    pg_rows = (
                        await session.execute(
                            text(
                                "SELECT kc.id, kc.content, kd.filename, "
                                "1 - (kc.embedding <=> CAST(:qvec AS vector)) AS sem_score "
                                "FROM knowledge_chunks kc "
                                "JOIN knowledge_documents kd ON kd.id = kc.document_id "
                                "WHERE kc.organization_id = :org_id "
                                "AND kc.knowledge_source_id = :sid "
                                "AND kc.embedding IS NOT NULL "
                                "ORDER BY kc.embedding <=> CAST(:qvec AS vector) ASC "
                                "LIMIT :lim"
                            ),
                            {
                                "qvec": vec_literal,
                                "org_id": str(self._organization_id),
                                "sid": str(link.knowledge_source_id),
                                "lim": max(link.top_k * 3, 12),
                            },
                        )
                    ).mappings().all()
                    for row in pg_rows:
                        lex = _lexical_similarity(query, str(row["content"]))
                        score = 0.65 * max(0.0, float(row["sem_score"] or 0.0)) + 0.35 * lex
                        link_matches[str(row["id"])] = RetrievedChunk(
                            knowledge_source_id=link.knowledge_source_id,
                            source_name=link.knowledge_source_name,
                            filename=str(row["filename"]),
                            content=str(row["content"]),
                            score=score,
                        )

                lex_rows = (
                    await session.execute(
                        text(
                            "SELECT kc.id, kc.content, kc.embedding, kd.filename "
                            "FROM knowledge_chunks kc "
                            "JOIN knowledge_documents kd ON kd.id = kc.document_id "
                            "WHERE kc.organization_id = :org_id "
                            "AND kc.knowledge_source_id = :sid "
                            "LIMIT 300"
                        ),
                        {
                            "org_id": str(self._organization_id),
                            "sid": str(link.knowledge_source_id),
                        },
                    )
                ).mappings().all()

                for row in lex_rows:
                    content = str(row["content"])
                    lex = _lexical_similarity(query, content)
                    emb = _parse_embedding(row["embedding"]) if not is_pg and q_vec else None
                    if q_vec is not None and emb is not None:
                        used_dense = True
                        sem = _cosine_similarity(q_vec, emb)
                        score = 0.65 * sem + 0.35 * lex
                    else:
                        score = lex

                    cid = str(row["id"])
                    prev = link_matches.get(cid)
                    if prev is None or score > prev.score:
                        link_matches[cid] = RetrievedChunk(
                            knowledge_source_id=link.knowledge_source_id,
                            source_name=link.knowledge_source_name,
                            filename=str(row["filename"]),
                            content=content,
                            score=score,
                        )

                filtered = sorted(
                    (m for m in link_matches.values() if m.score >= link.min_score),
                    key=lambda m: m.score,
                    reverse=True,
                )[: link.top_k]
                collected.extend(filtered)

        collected.sort(key=lambda m: m.score, reverse=True)
        final_limit = max_results or max(link.top_k for link in self._links)
        top_matches = collected[:final_limit]
        rag_ms = int((time.perf_counter() - started) * 1000)
        mode = "hybrid" if used_dense else "lexical"
        logger.info(
            "knowledge.search_completed",
            rag_ms=rag_ms,
            match_count=len(top_matches),
            retrieval_mode=mode,
        )
        return top_matches, rag_ms, mode

    async def close(self) -> None:
        if self._owns_engine:
            await self._engine.dispose()
