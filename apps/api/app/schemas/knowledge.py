"""Knowledge base schemas."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class DocumentCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    content: str = Field(..., min_length=1, max_length=500_000)
    source: str = Field(default="manual", max_length=50)
    metadata: dict[str, Any] | None = None


class DocumentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    source: str
    chunk_count: int
    meta: dict[str, Any]
    created_at: datetime


class DocumentDetail(DocumentRead):
    content: str


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=1000)
    top_k: int = Field(default=5, ge=1, le=20)


class SearchResult(BaseModel):
    chunk_id: UUID
    document_id: UUID
    document_title: str
    position: int
    content: str
    score: float


class AskRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=2000)


class AskResponse(BaseModel):
    answer: str
    answerable: bool
    engine: str
    citations: list[SearchResult]


class KnowledgeStats(BaseModel):
    documents: int
    chunks: int
    embedder: str
