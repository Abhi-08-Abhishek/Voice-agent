from __future__ import annotations

import asyncio
import time
import uuid
from typing import Any

import structlog
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import AppError, NotFoundError, ValidationDomainError
from app.core.security import SecretCipher
from app.db.models.agent import AgentKnowledgeSource, AgentVersion
from app.db.models.knowledge import (
    FaqCacheEntry,
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeSource,
)
from app.db.models.provider import ProviderConfiguration
from app.repositories.agent_repo import AgentRepository
from app.repositories.knowledge_repo import KnowledgeRepository
from app.schemas.knowledge import (
    AgentKnowledgeLinkItem,
    AgentKnowledgeLinkOut,
    KnowledgeGraphMatchOut,
    KnowledgeGraphRelationOut,
    KnowledgeQueryRequest,
    KnowledgeQueryResponse,
    KnowledgeSearchMatchOut,
    KnowledgeSourceCreate,
    KnowledgeStoreRecommendationOut,
    KnowledgeTextIngestRequest,
)
from app.services.knowledge_graph_extractor import (
    extract_graph_entities_and_edges,
    recommend_storage_mode,
)
from app.services.knowledge_ingestion import (
    chunk_text,
    compute_sha256,
    extract_text_from_bytes,
    generate_embeddings,
    lexical_similarity,
)
from app.services.neo4j_service import Neo4jGraphService
from app.services.storage_service import LocalDocumentStorage

logger = structlog.get_logger(__name__)
MAX_UPLOAD_BYTES = 15 * 1024 * 1024


class KnowledgeService:
    """Tenant-scoped knowledge base management, document indexing, and hybrid RAG query."""

    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self._session = session
        self._settings = settings
        self._repo = KnowledgeRepository(session)
        self._agent_repo = AgentRepository(session)
        self._storage = LocalDocumentStorage(settings)
        self._neo4j = Neo4jGraphService(session, settings)
        self._cipher = SecretCipher(settings.encryption_key)

    async def recommend_store(
        self,
        organization_id: uuid.UUID,
        *,
        filename: str,
        data: bytes,
    ) -> KnowledgeStoreRecommendationOut:
        """Analyze uploaded file data and recommend Vector, Neo4j Graph, or Hybrid store."""
        rec = recommend_storage_mode(filename, data)
        has_neo4j = await self._neo4j.has_org_graph_provider(organization_id)
        return KnowledgeStoreRecommendationOut(
            filename=filename,
            recommended_mode=rec["recommended_mode"],
            reason=rec["reason"],
            detected_columns=rec["detected_columns"],
            record_count=rec["record_count"],
            has_neo4j_provider=has_neo4j,
        )

    async def list_sources(
        self, organization_id: uuid.UUID, *, page: int = 1, page_size: int = 20
    ) -> tuple[list[KnowledgeSource], int, int]:
        return await self._repo.list_sources(organization_id, page=page, page_size=page_size)

    async def create_source(
        self, organization_id: uuid.UUID, payload: KnowledgeSourceCreate
    ) -> KnowledgeSource:
        if payload.storage_mode in (
            "neo4j_graph",
            "hybrid",
        ) and not await self._neo4j.has_org_graph_provider(organization_id):
            raise ValidationDomainError(
                "Configure an active Neo4j Graph DB in Settings -> Providers before creating a "
                "graph or hybrid knowledge base."
            )

        source = KnowledgeSource(
            organization_id=organization_id,
            name=payload.name.strip(),
            description=payload.description.strip() if payload.description else None,
            source_type=payload.source_type,
            storage_mode=payload.storage_mode,
            embedding_model=payload.embedding_model,
            status="active",
        )
        self._repo.add_source(source)
        await self._session.commit()
        await self._session.refresh(source)
        return source

    async def get_source(self, organization_id: uuid.UUID, source_id: uuid.UUID) -> KnowledgeSource:
        source = await self._repo.get_source(organization_id, source_id)
        if not source:
            raise NotFoundError("Knowledge base not found")
        return source

    async def _invalidate_faq_cache_for_source(
        self, organization_id: uuid.UUID, source_id: uuid.UUID
    ) -> None:
        """Purge cached FAQ responses for agent versions linked to an updated/deleted KB source."""
        agent_ids = (
            (
                await self._session.execute(
                    select(AgentKnowledgeSource.agent_id).where(
                        AgentKnowledgeSource.organization_id == organization_id,
                        AgentKnowledgeSource.knowledge_source_id == source_id,
                    )
                )
            )
            .scalars()
            .all()
        )
        if not agent_ids:
            return
        version_ids = (
            (
                await self._session.execute(
                    select(AgentVersion.id).where(
                        AgentVersion.organization_id == organization_id,
                        AgentVersion.agent_id.in_(list(agent_ids)),
                    )
                )
            )
            .scalars()
            .all()
        )
        if version_ids:
            await self._session.execute(
                delete(FaqCacheEntry).where(
                    FaqCacheEntry.organization_id == organization_id,
                    FaqCacheEntry.agent_version_id.in_(list(version_ids)),
                )
            )

    async def delete_source(self, organization_id: uuid.UUID, source_id: uuid.UUID) -> None:
        docs = await self._repo.list_documents(organization_id, source_id)
        await self._invalidate_faq_cache_for_source(organization_id, source_id)
        deleted = await self._repo.delete_source(organization_id, source_id)
        if deleted == 0:
            raise NotFoundError("Knowledge base not found")
        await self._neo4j.delete_source_or_document(
            organization_id=organization_id, source_id=source_id
        )
        await self._session.commit()
        for doc in docs:
            self._storage.delete_document(doc.storage_key)

    async def list_documents(
        self, organization_id: uuid.UUID, source_id: uuid.UUID
    ) -> list[KnowledgeDocument]:
        await self.get_source(organization_id, source_id)
        return await self._repo.list_documents(organization_id, source_id)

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
            key = str(creds.get("api_key", "")).strip()
            if key:
                return key
        return ""

    async def _enqueue_ingestion(
        self, organization_id: uuid.UUID, source_id: uuid.UUID, document_id: uuid.UUID
    ) -> None:
        from app.services.background_jobs import enqueue_job

        await enqueue_job(
            self._settings,
            "ingest_knowledge_document",
            str(organization_id),
            str(source_id),
            str(document_id),
            job_id=f"ingest:{document_id}",
        )

    async def upload_and_ingest_document(
        self,
        organization_id: uuid.UUID,
        source_id: uuid.UUID,
        *,
        filename: str,
        data: bytes,
        process_async: bool = False,
    ) -> KnowledgeDocument:
        source = await self.get_source(organization_id, source_id)
        if len(data) > MAX_UPLOAD_BYTES:
            raise ValidationDomainError(
                f"Document exceeds maximum upload size of {MAX_UPLOAD_BYTES // (1024 * 1024)}MB"
            )

        if source.storage_mode in ("neo4j_graph", "hybrid"):
            # Fail fast before saving if Neo4j credentials are missing or invalid
            await self._neo4j.get_org_credentials(organization_id)

        extracted_text = await asyncio.to_thread(extract_text_from_bytes, filename, data)
        doc_id = uuid.uuid4()
        storage_key = self._storage.save_document(
            organization_id=organization_id,
            knowledge_source_id=source_id,
            document_id=doc_id,
            filename=filename,
            data=data,
        )
        doc = KnowledgeDocument(
            id=doc_id,
            organization_id=organization_id,
            knowledge_source_id=source_id,
            filename=filename,
            storage_key=storage_key,
            content_hash=compute_sha256(data),
            chunk_count=0,
            status="pending",
        )
        self._repo.add_document(doc)
        await self._session.commit()

        if process_async:
            await self._enqueue_ingestion(organization_id, source_id, doc.id)
            await self._session.refresh(doc)
            return doc

        await self._index_document_payload(
            organization_id=organization_id,
            source=source,
            document=doc,
            filename=filename,
            raw_bytes=data,
            extracted_text=extracted_text,
        )
        await self._session.refresh(doc)
        return doc

    async def ingest_text_or_faqs(
        self,
        organization_id: uuid.UUID,
        source_id: uuid.UUID,
        payload: KnowledgeTextIngestRequest,
    ) -> KnowledgeDocument:
        await self.get_source(organization_id, source_id)
        parts: list[str] = []
        if payload.text_content:
            parts.append(payload.text_content.strip())
        for faq in payload.faqs:
            parts.append(f"Q: {faq.question.strip()}\nA: {faq.answer.strip()}")
        combined = "\n\n".join(parts).strip()
        if not combined:
            raise ValidationDomainError("Provide either text_content or at least one FAQ pair")

        safe_title = f"{payload.title.strip().replace(' ', '_').lower()}.md"
        return await self.upload_and_ingest_document(
            organization_id,
            source_id,
            filename=safe_title,
            data=combined.encode("utf-8"),
            process_async=False,
        )

    async def _index_document_payload(
        self,
        *,
        organization_id: uuid.UUID,
        source: KnowledgeSource,
        document: KnowledgeDocument,
        filename: str,
        raw_bytes: bytes,
        extracted_text: str,
    ) -> None:
        """Index document chunks into Postgres Vector Store and/or entities into Neo4j Graph DB."""
        try:
            total_indexed = 0
            if source.storage_mode in ("vector", "hybrid"):
                pieces = chunk_text(extracted_text)
                api_key = await self._resolve_embedding_api_key(organization_id)
                embeddings = await generate_embeddings(
                    pieces, api_key=api_key, model=source.embedding_model
                )

                chunks: list[KnowledgeChunk] = []
                for idx, piece in enumerate(pieces):
                    vec = embeddings[idx]
                    chunks.append(
                        KnowledgeChunk(
                            organization_id=organization_id,
                            knowledge_source_id=source.id,
                            document_id=document.id,
                            chunk_index=idx,
                            content=piece,
                            metadata_json={
                                "filename": document.filename,
                                "embedding_mode": "dense",
                            },
                            embedding=vec,
                        )
                    )

                await self._repo.replace_document_chunks(organization_id, document.id, chunks)
                total_indexed += len(chunks)
            else:
                await self._repo.replace_document_chunks(organization_id, document.id, [])

            if source.storage_mode in ("neo4j_graph", "hybrid"):
                nodes, edges = extract_graph_entities_and_edges(filename, raw_bytes)
                stats = await self._neo4j.upsert_document_graph(
                    organization_id=organization_id,
                    source_id=source.id,
                    document_id=document.id,
                    nodes=nodes,
                    edges=edges,
                )
                if source.storage_mode == "neo4j_graph":
                    total_indexed = stats["nodes"]

            document.chunk_count = total_indexed
            document.status = "indexed"
            document.error_message = None
            await self._invalidate_faq_cache_for_source(organization_id, source.id)
            await self._session.commit()
        except Exception as exc:
            await self._session.rollback()
            doc = await self._repo.get_document(organization_id, source.id, document.id)
            if doc:
                doc.status = "failed"
                doc.error_message = str(exc)[:500]
                await self._session.commit()
            if isinstance(exc, AppError):
                raise
            raise ValidationDomainError(f"Knowledge ingestion failed: {exc}") from exc

    async def delete_document(
        self, organization_id: uuid.UUID, source_id: uuid.UUID, document_id: uuid.UUID
    ) -> None:
        doc = await self._repo.get_document(organization_id, source_id, document_id)
        if not doc:
            raise NotFoundError("Knowledge document not found")
        await self._neo4j.delete_source_or_document(
            organization_id=organization_id, source_id=source_id, document_id=document_id
        )
        await self._invalidate_faq_cache_for_source(organization_id, source_id)
        await self._repo.delete_document(organization_id, source_id, document_id)
        await self._session.commit()
        self._storage.delete_document(doc.storage_key)

    async def _search_vector_source(
        self,
        *,
        organization_id: uuid.UUID,
        source: KnowledgeSource,
        query: str,
        top_k: int,
        min_score: float,
        query_embeddings: dict[str, list[float]] | None = None,
    ) -> tuple[list[KnowledgeSearchMatchOut], str]:
        """Run pgvector + lexical hybrid search for a single knowledge source."""
        count = await self._repo.count_chunks_with_embeddings(organization_id, source.id)
        if count == 0:
            rows = await self._repo.fetch_source_chunks(organization_id, source.id, limit=1)
            if rows:
                raise ValidationDomainError(
                    "Reindex this knowledge source to create dense embeddings"
                )
            return [], "vector"
        cache = query_embeddings if query_embeddings is not None else {}
        if source.embedding_model not in cache:
            api_key = await self._resolve_embedding_api_key(organization_id)
            vectors = await generate_embeddings(
                [query], api_key=api_key, model=source.embedding_model
            )
            cache[source.embedding_model] = vectors[0]
        query_vec = cache[source.embedding_model]
        candidates = await self._repo.fetch_pgvector_candidates(
            organization_id, source.id, query_vec, limit=max(top_k * 4, 20)
        )
        scored = {}
        for chunk, filename, semantic_score in candidates:
            score = 0.65 * max(0.0, semantic_score) + 0.35 * lexical_similarity(
                query, chunk.content
            )
            scored[chunk.id] = (chunk, filename, score)
        retrieval_mode = "hybrid"
        ranked = sorted(scored.values(), key=lambda item: item[2], reverse=True)
        matches = [
            KnowledgeSearchMatchOut(
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                knowledge_source_id=chunk.knowledge_source_id,
                filename=fname,
                chunk_index=chunk.chunk_index,
                content=chunk.content,
                score=round(score, 4),
                metadata_json=dict(chunk.metadata_json or {}),
            )
            for chunk, fname, score in ranked
            if score >= min_score
        ][:top_k]
        return matches, retrieval_mode

    @staticmethod
    def _to_graph_match_out(raw: dict[str, Any]) -> KnowledgeGraphMatchOut:
        return KnowledgeGraphMatchOut(
            entity_key=raw["entity_key"],
            source_id=raw["source_id"],
            document_id=raw["document_id"],
            entity_type=raw["entity_type"],
            name=raw["name"],
            summary=raw["summary"],
            category=raw.get("category"),
            price=raw.get("price"),
            currency=raw.get("currency"),
            in_stock=raw.get("in_stock"),
            action_url=raw.get("action_url"),
            attributes=raw.get("attributes") or {},
            relations=[KnowledgeGraphRelationOut(**rel) for rel in (raw.get("relations") or [])],
            score=raw["score"],
        )

    async def query_source(
        self,
        organization_id: uuid.UUID,
        source_id: uuid.UUID,
        payload: KnowledgeQueryRequest,
    ) -> KnowledgeQueryResponse:
        started = time.perf_counter()
        source = await self.get_source(organization_id, source_id)

        vector_ms = 0
        graph_ms = 0
        matches: list[KnowledgeSearchMatchOut] = []
        graph_matches: list[KnowledgeGraphMatchOut] = []
        retrieval_mode = source.storage_mode

        if source.storage_mode in ("vector", "hybrid"):
            v_start = time.perf_counter()
            matches, vec_mode = await self._search_vector_source(
                organization_id=organization_id,
                source=source,
                query=payload.query,
                top_k=payload.top_k,
                min_score=payload.min_score,
            )
            vector_ms = int((time.perf_counter() - v_start) * 1000)
            if source.storage_mode == "vector":
                retrieval_mode = vec_mode

        if source.storage_mode in ("neo4j_graph", "hybrid") and payload.include_graph:
            g_start = time.perf_counter()
            raw_graph = await self._neo4j.query_graph(
                organization_id=organization_id,
                source_ids=[source.id],
                query=payload.query,
                top_k=payload.top_k,
                max_price=payload.max_price,
                min_price=payload.min_price,
                category=payload.category,
                in_stock_only=payload.in_stock_only,
            )
            graph_matches = [self._to_graph_match_out(item) for item in raw_graph]
            graph_ms = int((time.perf_counter() - g_start) * 1000)
            if source.storage_mode == "hybrid":
                retrieval_mode = "vector+neo4j_graph"
            else:
                retrieval_mode = "neo4j_graph"

        rag_ms = int((time.perf_counter() - started) * 1000)
        return KnowledgeQueryResponse(
            query=payload.query,
            retrieval_mode=retrieval_mode,
            storage_mode=source.storage_mode,
            rag_ms=rag_ms,
            vector_ms=vector_ms,
            graph_ms=graph_ms,
            matches=matches,
            graph_matches=graph_matches,
        )

    async def search_agent_knowledge(
        self,
        *,
        organization_id: uuid.UUID,
        agent_id: uuid.UUID,
        query: str,
        top_k: int = 4,
        max_price: float | None = None,
        min_price: float | None = None,
        category: str | None = None,
        in_stock_only: bool = False,
    ) -> KnowledgeQueryResponse:
        """Query every knowledge base linked to an agent across Vector and Neo4j stores."""
        started = time.perf_counter()
        rows = await self._repo.list_agent_links(organization_id, agent_id)
        if not rows:
            return KnowledgeQueryResponse(
                query=query,
                retrieval_mode="none",
                storage_mode="none",
                rag_ms=0,
                matches=[],
                graph_matches=[],
            )

        query_embeddings: dict[str, list[float]] = {}
        all_vector: list[KnowledgeSearchMatchOut] = []
        neo4j_source_ids: list[uuid.UUID] = []
        vector_ms = 0
        graph_ms = 0

        for link, _name in rows:
            src = await self._repo.get_source(organization_id, link.knowledge_source_id)
            if not src or src.status != "active":
                continue
            if src.storage_mode in ("vector", "hybrid"):
                v_start = time.perf_counter()
                v_hits, _ = await self._search_vector_source(
                    organization_id=organization_id,
                    source=src,
                    query=query,
                    top_k=min(top_k, link.top_k),
                    min_score=link.min_score,
                    query_embeddings=query_embeddings,
                )
                vector_ms += int((time.perf_counter() - v_start) * 1000)
                all_vector.extend(v_hits)
            if src.storage_mode in ("neo4j_graph", "hybrid"):
                neo4j_source_ids.append(src.id)

        all_vector.sort(key=lambda m: m.score, reverse=True)
        graph_matches: list[KnowledgeGraphMatchOut] = []
        if neo4j_source_ids:
            g_start = time.perf_counter()
            raw_graph = await self._neo4j.query_graph(
                organization_id=organization_id,
                source_ids=neo4j_source_ids,
                query=query,
                top_k=top_k,
                max_price=max_price,
                min_price=min_price,
                category=category,
                in_stock_only=in_stock_only,
            )
            graph_matches = [self._to_graph_match_out(item) for item in raw_graph]
            graph_ms = int((time.perf_counter() - g_start) * 1000)

        modes = []
        if all_vector:
            modes.append("vector")
        if graph_matches:
            modes.append("neo4j_graph")
        return KnowledgeQueryResponse(
            query=query,
            retrieval_mode="+".join(modes) if modes else "none",
            storage_mode="+".join(modes) if modes else "vector",
            rag_ms=int((time.perf_counter() - started) * 1000),
            vector_ms=vector_ms,
            graph_ms=graph_ms,
            matches=all_vector[:top_k],
            graph_matches=graph_matches[:top_k],
        )

    async def list_agent_knowledge_links(
        self, organization_id: uuid.UUID, agent_id: uuid.UUID
    ) -> list[AgentKnowledgeLinkOut]:
        agent = await self._agent_repo.get_agent(
            organization_id, agent_id, with_active_version=False
        )
        if not agent:
            raise NotFoundError("Voice agent not found")
        rows = await self._repo.list_agent_links(organization_id, agent_id)
        return [
            AgentKnowledgeLinkOut(
                id=link.id,
                agent_id=link.agent_id,
                knowledge_source_id=link.knowledge_source_id,
                knowledge_source_name=name,
                top_k=link.top_k,
                min_score=link.min_score,
                created_at=link.created_at,
            )
            for link, name in rows
        ]

    async def replace_agent_knowledge_links(
        self,
        organization_id: uuid.UUID,
        agent_id: uuid.UUID,
        items: list[AgentKnowledgeLinkItem],
    ) -> list[AgentKnowledgeLinkOut]:
        agent = await self._agent_repo.get_agent(
            organization_id, agent_id, with_active_version=False
        )
        if not agent:
            raise NotFoundError("Voice agent not found")

        seen: set[uuid.UUID] = set()
        models: list[AgentKnowledgeSource] = []
        for item in items:
            if item.knowledge_source_id in seen:
                continue
            seen.add(item.knowledge_source_id)
            source = await self._repo.get_source(organization_id, item.knowledge_source_id)
            if not source:
                raise ValidationDomainError(
                    f"Knowledge base {item.knowledge_source_id} not found for this organization"
                )
            models.append(
                AgentKnowledgeSource(
                    agent_id=agent_id,
                    knowledge_source_id=item.knowledge_source_id,
                    organization_id=organization_id,
                    top_k=item.top_k,
                    min_score=item.min_score,
                )
            )

        await self._repo.replace_agent_links(organization_id, agent_id, models)
        await self._session.commit()
        return await self.list_agent_knowledge_links(organization_id, agent_id)

    async def execute_stored_document_ingestion(
        self, organization_id: uuid.UUID, source_id: uuid.UUID, document_id: uuid.UUID
    ) -> dict[str, Any]:
        """Entrypoint used by ARQ workers to ingest a previously uploaded document."""
        source = await self.get_source(organization_id, source_id)
        doc = await self._repo.get_document(organization_id, source_id, document_id)
        if not doc:
            raise NotFoundError("Knowledge document not found")
        data = self._storage.read_document(doc.storage_key)
        text = extract_text_from_bytes(doc.filename, data)
        await self._index_document_payload(
            organization_id=organization_id,
            source=source,
            document=doc,
            filename=doc.filename,
            raw_bytes=data,
            extracted_text=text,
        )
        return {"document_id": str(doc.id), "chunk_count": doc.chunk_count, "status": doc.status}
