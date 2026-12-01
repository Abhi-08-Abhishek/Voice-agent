from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from agent_core.constants import DEFAULT_EMBEDDING_MODEL

KnowledgeSourceType = Literal["document", "pdf", "txt", "markdown", "url", "faq"]
KnowledgeStorageMode = Literal["vector", "neo4j_graph", "hybrid"]


class KnowledgeSourceCreate(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=2000)
    source_type: KnowledgeSourceType = "document"
    storage_mode: KnowledgeStorageMode = "vector"
    embedding_model: str = Field(default=DEFAULT_EMBEDDING_MODEL, min_length=2, max_length=120)


class KnowledgeSourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    name: str
    description: str | None
    source_type: str
    storage_mode: str = "vector"
    embedding_model: str
    status: str
    created_at: datetime
    updated_at: datetime


class KnowledgeStoreRecommendationOut(BaseModel):
    filename: str
    recommended_mode: KnowledgeStorageMode
    reason: str
    detected_columns: list[str] = Field(default_factory=list)
    record_count: int = 0
    has_neo4j_provider: bool = False


class KnowledgeDocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    knowledge_source_id: uuid.UUID
    filename: str
    storage_key: str
    content_hash: str
    chunk_count: int
    status: str
    error_message: str | None
    created_at: datetime
    updated_at: datetime


class FaqPair(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    answer: str = Field(min_length=1, max_length=8000)


class KnowledgeTextIngestRequest(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    text_content: str | None = Field(default=None, min_length=5, max_length=200000)
    faqs: list[FaqPair] = Field(default_factory=list)


class KnowledgeQueryRequest(BaseModel):
    query: str = Field(min_length=2, max_length=1000)
    top_k: int = Field(default=4, ge=1, le=20)
    min_score: float = Field(default=0.1, ge=0.0, le=1.0)
    max_price: float | None = Field(default=None, ge=0.0)
    min_price: float | None = Field(default=None, ge=0.0)
    category: str | None = Field(default=None, max_length=120)
    in_stock_only: bool = False
    include_graph: bool = True


class KnowledgeSearchMatchOut(BaseModel):
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    knowledge_source_id: uuid.UUID
    filename: str
    chunk_index: int
    content: str
    score: float
    metadata_json: dict[str, Any]


class KnowledgeGraphRelationOut(BaseModel):
    relation: str
    direction: str
    entity_key: str
    entity_type: str | None = None
    name: str | None = None
    price: float | None = None
    in_stock: bool | None = None
    action_url: str | None = None


class KnowledgeGraphMatchOut(BaseModel):
    entity_key: str
    source_id: str
    document_id: str
    entity_type: str
    name: str
    summary: str
    category: str | None = None
    price: float | None = None
    currency: str | None = None
    in_stock: bool | None = None
    action_url: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)
    relations: list[KnowledgeGraphRelationOut] = Field(default_factory=list)
    score: float


class KnowledgeQueryResponse(BaseModel):
    query: str
    retrieval_mode: str
    storage_mode: str = "vector"
    rag_ms: int
    vector_ms: int = 0
    graph_ms: int = 0
    matches: list[KnowledgeSearchMatchOut]
    graph_matches: list[KnowledgeGraphMatchOut] = Field(default_factory=list)


class AgentKnowledgeLinkItem(BaseModel):
    knowledge_source_id: uuid.UUID
    top_k: int = Field(default=4, ge=1, le=20)
    min_score: float = Field(default=0.15, ge=0.0, le=1.0)


class AgentKnowledgeLinksUpdate(BaseModel):
    links: list[AgentKnowledgeLinkItem] = Field(default_factory=list)


class AgentKnowledgeLinkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    agent_id: uuid.UUID
    knowledge_source_id: uuid.UUID
    knowledge_source_name: str
    top_k: int
    min_score: float
    created_at: datetime
