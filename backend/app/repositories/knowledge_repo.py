from __future__ import annotations

import uuid

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.agent import AgentKnowledgeSource
from app.db.models.knowledge import KnowledgeChunk, KnowledgeDocument, KnowledgeSource
from app.repositories.base import paginate_select


class KnowledgeRepository:
    """Tenant-scoped persistence for knowledge sources, documents, chunks, and agent links."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_sources(
        self,
        organization_id: uuid.UUID,
        *,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[KnowledgeSource], int, int]:
        stmt = (
            select(KnowledgeSource)
            .where(KnowledgeSource.organization_id == organization_id)
            .order_by(KnowledgeSource.updated_at.desc())
        )
        return await paginate_select(self._session, stmt, page=page, page_size=page_size)

    async def get_source(
        self, organization_id: uuid.UUID, source_id: uuid.UUID
    ) -> KnowledgeSource | None:
        stmt = select(KnowledgeSource).where(
            KnowledgeSource.id == source_id,
            KnowledgeSource.organization_id == organization_id,
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    def add_source(self, source: KnowledgeSource) -> KnowledgeSource:
        self._session.add(source)
        return source

    async def delete_source(self, organization_id: uuid.UUID, source_id: uuid.UUID) -> int:
        stmt = delete(KnowledgeSource).where(
            KnowledgeSource.id == source_id,
            KnowledgeSource.organization_id == organization_id,
        )
        result = await self._session.execute(stmt)
        return int(result.rowcount or 0)

    async def list_documents(
        self, organization_id: uuid.UUID, source_id: uuid.UUID
    ) -> list[KnowledgeDocument]:
        stmt = (
            select(KnowledgeDocument)
            .where(
                KnowledgeDocument.organization_id == organization_id,
                KnowledgeDocument.knowledge_source_id == source_id,
            )
            .order_by(KnowledgeDocument.created_at.desc())
        )
        return list((await self._session.execute(stmt)).scalars().all())

    async def get_document(
        self,
        organization_id: uuid.UUID,
        source_id: uuid.UUID,
        document_id: uuid.UUID,
    ) -> KnowledgeDocument | None:
        stmt = select(KnowledgeDocument).where(
            KnowledgeDocument.id == document_id,
            KnowledgeDocument.organization_id == organization_id,
            KnowledgeDocument.knowledge_source_id == source_id,
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    def add_document(self, document: KnowledgeDocument) -> KnowledgeDocument:
        self._session.add(document)
        return document

    async def delete_document(
        self,
        organization_id: uuid.UUID,
        source_id: uuid.UUID,
        document_id: uuid.UUID,
    ) -> int:
        stmt = delete(KnowledgeDocument).where(
            KnowledgeDocument.id == document_id,
            KnowledgeDocument.organization_id == organization_id,
            KnowledgeDocument.knowledge_source_id == source_id,
        )
        result = await self._session.execute(stmt)
        return int(result.rowcount or 0)

    async def replace_document_chunks(
        self,
        organization_id: uuid.UUID,
        document_id: uuid.UUID,
        chunks: list[KnowledgeChunk],
    ) -> None:
        await self._session.execute(
            delete(KnowledgeChunk).where(
                KnowledgeChunk.organization_id == organization_id,
                KnowledgeChunk.document_id == document_id,
            )
        )
        if chunks:
            self._session.add_all(chunks)

    async def count_chunks_with_embeddings(
        self, organization_id: uuid.UUID, source_id: uuid.UUID
    ) -> int:
        stmt = select(func.count()).where(
            KnowledgeChunk.organization_id == organization_id,
            KnowledgeChunk.knowledge_source_id == source_id,
            KnowledgeChunk.embedding.is_not(None),
        )
        return int((await self._session.execute(stmt)).scalar_one())

    async def fetch_pgvector_candidates(
        self,
        organization_id: uuid.UUID,
        source_id: uuid.UUID,
        query_embedding: list[float],
        limit: int = 20,
    ) -> list[tuple[KnowledgeChunk, str, float]]:
        distance_expr = KnowledgeChunk.embedding.cosine_distance(query_embedding)
        stmt = (
            select(
                KnowledgeChunk,
                KnowledgeDocument.filename,
                (1.0 - distance_expr).label("similarity"),
            )
            .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
            .where(
                KnowledgeChunk.organization_id == organization_id,
                KnowledgeChunk.knowledge_source_id == source_id,
                KnowledgeChunk.embedding.is_not(None),
            )
            .order_by(distance_expr.asc())
            .limit(limit)
        )
        rows = (await self._session.execute(stmt)).all()
        return [(row[0], str(row[1]), float(row[2] or 0.0)) for row in rows]

    async def fetch_source_chunks(
        self,
        organization_id: uuid.UUID,
        source_id: uuid.UUID,
        *,
        limit: int = 500,
    ) -> list[tuple[KnowledgeChunk, str]]:
        stmt = (
            select(KnowledgeChunk, KnowledgeDocument.filename)
            .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
            .where(
                KnowledgeChunk.organization_id == organization_id,
                KnowledgeChunk.knowledge_source_id == source_id,
            )
            .order_by(KnowledgeChunk.created_at.desc(), KnowledgeChunk.chunk_index.asc())
            .limit(limit)
        )
        rows = (await self._session.execute(stmt)).all()
        return [(row[0], str(row[1])) for row in rows]

    async def list_agent_links(
        self, organization_id: uuid.UUID, agent_id: uuid.UUID
    ) -> list[tuple[AgentKnowledgeSource, str]]:
        stmt = (
            select(AgentKnowledgeSource, KnowledgeSource.name)
            .join(
                KnowledgeSource,
                KnowledgeSource.id == AgentKnowledgeSource.knowledge_source_id,
            )
            .where(
                AgentKnowledgeSource.organization_id == organization_id,
                AgentKnowledgeSource.agent_id == agent_id,
            )
            .order_by(KnowledgeSource.name.asc())
        )
        rows = (await self._session.execute(stmt)).all()
        return [(row[0], str(row[1])) for row in rows]

    async def replace_agent_links(
        self,
        organization_id: uuid.UUID,
        agent_id: uuid.UUID,
        links: list[AgentKnowledgeSource],
    ) -> None:
        await self._session.execute(
            delete(AgentKnowledgeSource).where(
                AgentKnowledgeSource.organization_id == organization_id,
                AgentKnowledgeSource.agent_id == agent_id,
            )
        )
        if links:
            self._session.add_all(links)
