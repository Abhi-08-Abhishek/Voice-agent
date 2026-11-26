from __future__ import annotations

import time
import uuid
from typing import Any

import structlog
from arq import create_pool
from arq.connections import RedisSettings
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import AppError, NotFoundError, ValidationDomainError
from app.core.security import SecretCipher
from app.db.models.agent import AgentKnowledgeSource
from app.db.models.knowledge import KnowledgeChunk, KnowledgeDocument, KnowledgeSource
from app.db.models.provider import ProviderConfiguration
from app.repositories.agent_repo import AgentRepository
from app.repositories.knowledge_repo import KnowledgeRepository
from app.schemas.knowledge import (
    AgentKnowledgeLinkItem,
    AgentKnowledgeLinkOut,
    KnowledgeQueryRequest,
    KnowledgeQueryResponse,
    KnowledgeSearchMatchOut,
    KnowledgeSourceCreate,
    KnowledgeTextIngestRequest,
)
from app.services.knowledge_ingestion import (
    chunk_text,
    compute_sha256,
    cosine_similarity,
    extract_text_from_bytes,
    generate_embeddings,
    lexical_similarity,
)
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
        self._cipher = SecretCipher(settings.encryption_key)

    async def list_sources(
        self, organization_id: uuid.UUID, *, page: int = 1, page_size: int = 20
    ) -> tuple[list[KnowledgeSource], int, int]:
        return await self._repo.list_sources(organization_id, page=page, page_size=page_size)

    async def create_source(
        self, organization_id: uuid.UUID, payload: KnowledgeSourceCreate
    ) -> KnowledgeSource:
        source = KnowledgeSource(
            organization_id=organization_id,
            name=payload.name.strip(),
            description=payload.description.strip() if payload.description else None,
            source_type=payload.source_type,
            embedding_model=payload.embedding_model,
            status="active",
        )
        self._repo.add_source(source)
        await self._session.commit()
        await self._session.refresh(source)
        return source

    async def get_source(
        self, organization_id: uuid.UUID, source_id: uuid.UUID
    ) -> KnowledgeSource:
        source = await self._repo.get_source(organization_id, source_id)
        if not source:
            raise NotFoundError("Knowledge base not found")
        return source

    async def delete_source(self, organization_id: uuid.UUID, source_id: uuid.UUID) -> None:
        docs = await self._repo.list_documents(organization_id, source_id)
        deleted = await self._repo.delete_source(organization_id, source_id)
        if deleted == 0:
            raise NotFoundError("Knowledge base not found")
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

    async def _try_enqueue_ingestion(
        self, organization_id: uuid.UUID, source_id: uuid.UUID, document_id: uuid.UUID
    ) -> bool:
        if not self._settings.arq_enabled:
            return False
        pool = None
        try:
            pool = await create_pool(RedisSettings.from_dsn(self._settings.redis_url))
            await pool.enqueue_job(
                "ingest_knowledge_document",
                str(organization_id),
                str(source_id),
                str(document_id),
            )
            return True
        except Exception as exc:
            logger.warning("knowledge.arq_enqueue_failed", error=str(exc))
            return False
        finally:
            if pool is not None:
                await pool.aclose()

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

        extracted_text = extract_text_from_bytes(filename, data)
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

        if process_async and await self._try_enqueue_ingestion(organization_id, source_id, doc.id):
            await self._session.refresh(doc)
            return doc

        await self._index_text_into_document(
            organization_id=organization_id,
            source=source,
            document=doc,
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

    async def _index_text_into_document(
        self,
        *,
        organization_id: uuid.UUID,
        source: KnowledgeSource,
        document: KnowledgeDocument,
        extracted_text: str,
    ) -> None:
        try:
            pieces = chunk_text(extracted_text)
            api_key = await self._resolve_embedding_api_key(organization_id)
            embeddings = await generate_embeddings(
                pieces, api_key=api_key, model=source.embedding_model
            )

            chunks: list[KnowledgeChunk] = []
            for idx, piece in enumerate(pieces):
                vec = embeddings[idx] if embeddings is not None else None
                chunks.append(
                    KnowledgeChunk(
                        organization_id=organization_id,
                        knowledge_source_id=source.id,
                        document_id=document.id,
                        chunk_index=idx,
                        content=piece,
                        metadata_json={
                            "filename": document.filename,
                            "embedding_mode": "dense" if vec is not None else "lexical",
                        },
                        embedding=vec,
                    )
                )

            await self._repo.replace_document_chunks(organization_id, document.id, chunks)
            document.chunk_count = len(chunks)
            document.status = "indexed"
            document.error_message = None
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
        await self._repo.delete_document(organization_id, source_id, document_id)
        await self._session.commit()
        self._storage.delete_document(doc.storage_key)

    async def query_source(
        self,
        organization_id: uuid.UUID,
        source_id: uuid.UUID,
        payload: KnowledgeQueryRequest,
    ) -> KnowledgeQueryResponse:
        started = time.perf_counter()
        source = await self.get_source(organization_id, source_id)

        embedded_count = await self._repo.count_chunks_with_embeddings(
            organization_id, source_id
        )
        api_key = (
            await self._resolve_embedding_api_key(organization_id)
            if embedded_count > 0
            else ""
        )

        query_vec: list[float] | None = None
        if api_key and embedded_count > 0:
            vecs = await generate_embeddings(
                [payload.query], api_key=api_key, model=source.embedding_model
            )
            query_vec = vecs[0] if vecs else None

        is_postgres = (
            self._session.bind is not None and self._session.bind.dialect.name == "postgresql"
        )

        scored: dict[uuid.UUID, tuple[KnowledgeChunk, str, float]] = {}
        retrieval_mode = "hybrid" if query_vec is not None else "lexical"

        if is_postgres and query_vec is not None:
            pg_candidates = await self._repo.fetch_pgvector_candidates(
                organization_id, source_id, query_vec, limit=max(payload.top_k * 4, 20)
            )
            for chunk, fname, sem_score in pg_candidates:
                lex_score = lexical_similarity(payload.query, chunk.content)
                combined = 0.65 * max(0.0, sem_score) + 0.35 * lex_score
                scored[chunk.id] = (chunk, fname, combined)

        # Also evaluate lexical candidates (or full chunks on SQLite) so exact terms never miss
        raw_rows = await self._repo.fetch_source_chunks(organization_id, source_id, limit=500)
        for chunk, fname in raw_rows:
            lex_score = lexical_similarity(payload.query, chunk.content)
            if query_vec is not None and isinstance(chunk.embedding, list):
                sem_score = cosine_similarity(query_vec, list(map(float, chunk.embedding)))
                score = 0.65 * sem_score + 0.35 * lex_score
            else:
                score = lex_score

            prev = scored.get(chunk.id)
            if prev is None or score > prev[2]:
                scored[chunk.id] = (chunk, fname, score)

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
            if score >= payload.min_score
        ][: payload.top_k]

        rag_ms = int((time.perf_counter() - started) * 1000)
        return KnowledgeQueryResponse(
            query=payload.query,
            retrieval_mode=retrieval_mode,
            rag_ms=rag_ms,
            matches=matches,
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
        await self._index_text_into_document(
            organization_id=organization_id,
            source=source,
            document=doc,
            extracted_text=text,
        )
        return {"document_id": str(doc.id), "chunk_count": doc.chunk_count, "status": doc.status}
