from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, Query, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, require_roles
from app.core.config import Settings, get_settings
from app.db.models.identity import User
from app.db.session import get_db_session
from app.schemas.common import MessageResponse, PaginatedResponse, PaginationMeta
from app.schemas.knowledge import (
    AgentKnowledgeLinkOut,
    AgentKnowledgeLinksUpdate,
    KnowledgeDocumentOut,
    KnowledgeQueryRequest,
    KnowledgeQueryResponse,
    KnowledgeSourceCreate,
    KnowledgeSourceOut,
    KnowledgeStoreRecommendationOut,
    KnowledgeTextIngestRequest,
)
from app.services.knowledge_service import KnowledgeService

router = APIRouter(tags=["Knowledge Bases"])


@router.get("/knowledge-bases", response_model=PaginatedResponse[KnowledgeSourceOut])
async def list_knowledge_bases(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> PaginatedResponse[KnowledgeSourceOut]:
    service = KnowledgeService(session, settings)
    items, total, total_pages = await service.list_sources(
        current_user.organization_id, page=page, page_size=page_size
    )
    return PaginatedResponse(
        items=[KnowledgeSourceOut.model_validate(item) for item in items],
        meta=PaginationMeta(page=page, page_size=page_size, total=total, total_pages=total_pages),
    )


@router.post(
    "/knowledge-bases",
    response_model=KnowledgeSourceOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_knowledge_base(
    payload: KnowledgeSourceCreate,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> KnowledgeSourceOut:
    service = KnowledgeService(session, settings)
    source = await service.create_source(current_user.organization_id, payload)
    return KnowledgeSourceOut.model_validate(source)


@router.post(
    "/knowledge-bases/recommend-store",
    response_model=KnowledgeStoreRecommendationOut,
)
async def recommend_knowledge_store(
    file: UploadFile = File(...),
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> KnowledgeStoreRecommendationOut:
    """Inspect a sample CSV/JSON/PDF/DOCX file and recommend Vector, Neo4j Graph, or Hybrid."""
    data = await file.read()
    service = KnowledgeService(session, settings)
    return await service.recommend_store(
        current_user.organization_id,
        filename=file.filename or "upload.txt",
        data=data,
    )


@router.get("/knowledge-bases/{source_id}", response_model=KnowledgeSourceOut)
async def get_knowledge_base(
    source_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> KnowledgeSourceOut:
    service = KnowledgeService(session, settings)
    source = await service.get_source(current_user.organization_id, source_id)
    return KnowledgeSourceOut.model_validate(source)


@router.delete("/knowledge-bases/{source_id}", response_model=MessageResponse)
async def delete_knowledge_base(
    source_id: uuid.UUID,
    current_user: User = Depends(require_roles("owner", "admin")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> MessageResponse:
    service = KnowledgeService(session, settings)
    await service.delete_source(current_user.organization_id, source_id)
    return MessageResponse(message="Knowledge base deleted")


@router.get(
    "/knowledge-bases/{source_id}/documents",
    response_model=list[KnowledgeDocumentOut],
)
async def list_knowledge_documents(
    source_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> list[KnowledgeDocumentOut]:
    service = KnowledgeService(session, settings)
    docs = await service.list_documents(current_user.organization_id, source_id)
    return [KnowledgeDocumentOut.model_validate(doc) for doc in docs]


@router.post(
    "/knowledge-bases/{source_id}/documents",
    response_model=KnowledgeDocumentOut,
    status_code=status.HTTP_201_CREATED,
)
async def upload_knowledge_document(
    source_id: uuid.UUID,
    file: UploadFile = File(...),
    process_async: bool = Query(default=False),
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> KnowledgeDocumentOut:
    """Upload a PDF, DOCX, TXT, MD, CSV, or JSON document for RAG chunking & indexing."""
    data = await file.read()
    service = KnowledgeService(session, settings)
    doc = await service.upload_and_ingest_document(
        current_user.organization_id,
        source_id,
        filename=file.filename or "document.txt",
        data=data,
        process_async=process_async,
    )
    return KnowledgeDocumentOut.model_validate(doc)


@router.post(
    "/knowledge-bases/{source_id}/ingest-text",
    response_model=KnowledgeDocumentOut,
    status_code=status.HTTP_201_CREATED,
)
async def ingest_knowledge_text(
    source_id: uuid.UUID,
    payload: KnowledgeTextIngestRequest,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> KnowledgeDocumentOut:
    """Ingest structured FAQs or raw product/policy markdown directly."""
    service = KnowledgeService(session, settings)
    doc = await service.ingest_text_or_faqs(current_user.organization_id, source_id, payload)
    return KnowledgeDocumentOut.model_validate(doc)


@router.delete(
    "/knowledge-bases/{source_id}/documents/{document_id}",
    response_model=MessageResponse,
)
async def delete_knowledge_document(
    source_id: uuid.UUID,
    document_id: uuid.UUID,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> MessageResponse:
    service = KnowledgeService(session, settings)
    await service.delete_document(current_user.organization_id, source_id, document_id)
    return MessageResponse(message="Knowledge document deleted")


@router.post(
    "/knowledge-bases/{source_id}/query",
    response_model=KnowledgeQueryResponse,
)
async def query_knowledge_base(
    source_id: uuid.UUID,
    payload: KnowledgeQueryRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> KnowledgeQueryResponse:
    """Preview hybrid semantic + lexical retrieval results and measured latency."""
    service = KnowledgeService(session, settings)
    return await service.query_source(current_user.organization_id, source_id, payload)


@router.get(
    "/agents/{agent_id}/knowledge-bases",
    response_model=list[AgentKnowledgeLinkOut],
)
async def get_agent_knowledge_bases(
    agent_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> list[AgentKnowledgeLinkOut]:
    service = KnowledgeService(session, settings)
    return await service.list_agent_knowledge_links(current_user.organization_id, agent_id)


@router.put(
    "/agents/{agent_id}/knowledge-bases",
    response_model=list[AgentKnowledgeLinkOut],
)
async def set_agent_knowledge_bases(
    agent_id: uuid.UUID,
    payload: AgentKnowledgeLinksUpdate,
    current_user: User = Depends(require_roles("owner", "admin", "operator")),
    session: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> list[AgentKnowledgeLinkOut]:
    service = KnowledgeService(session, settings)
    return await service.replace_agent_knowledge_links(
        current_user.organization_id, agent_id, payload.links
    )
