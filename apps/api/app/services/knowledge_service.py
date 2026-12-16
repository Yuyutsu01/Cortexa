"""Knowledge Base Service: ingest documents, search them, and answer questions."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import ResourceNotFoundError
from app.domain.enums import AuditAction
from app.llm.provider import LLMProvider, get_llm_provider
from app.models.knowledge import KnowledgeChunk, KnowledgeDocument
from app.rag.answer import AnswerResult, answer_question
from app.rag.chunking import chunk_text
from app.rag.embeddings import get_embedder
from app.rag.store import SearchHit, similarity_search
from app.repositories.base import TenantRepository
from app.schemas.common import PaginationParams, SortParams
from app.services.audit_service import AuditService
from app.services.base import BaseService


class KnowledgeService(BaseService):
    def __init__(self, session: AsyncSession, llm: LLMProvider | None = None) -> None:
        super().__init__(session)
        self.documents = TenantRepository(KnowledgeDocument, session)
        self.audit = AuditService(session)
        self._llm = llm

    async def add_document(
        self,
        organization_id: UUID,
        actor_id: UUID | None,
        title: str,
        content: str,
        source: str = "manual",
        metadata: dict[str, Any] | None = None,
    ) -> KnowledgeDocument:
        chunks = chunk_text(content)
        vectors = get_embedder().embed([c.content for c in chunks])
        async with self.transaction():
            document = KnowledgeDocument(
                title=title.strip(),
                source=source,
                content=content,
                chunk_count=len(chunks),
                meta={**(metadata or {}), "embedder": get_embedder().name},
                created_by_user_id=actor_id,
            )
            await self.documents.create(organization_id, document)
            for chunk, vector in zip(chunks, vectors, strict=True):
                self.session.add(
                    KnowledgeChunk(
                        organization_id=organization_id,
                        document_id=document.id,
                        position=chunk.position,
                        content=chunk.content,
                        token_estimate=chunk.token_estimate,
                        embedding=vector,
                    )
                )
            await self.audit.log_event(
                action=AuditAction.KNOWLEDGE_ADDED,
                resource_type="knowledge_document",
                resource_id=str(document.id),
                organization_id=organization_id,
                user_id=actor_id,
                changes={"title": document.title, "chunks": len(chunks)},
            )
        return document

    async def list_documents(
        self, organization_id: UUID, pagination: PaginationParams
    ) -> tuple[Sequence[KnowledgeDocument], int]:
        return await self.documents.list(
            organization_id, pagination, SortParams(sort_by="created_at", order="desc")
        )

    async def get_document(self, organization_id: UUID, document_id: UUID) -> KnowledgeDocument:
        document = await self.documents.get_by_id(organization_id, document_id)
        if document is None:
            raise ResourceNotFoundError("Knowledge document", document_id)
        return document

    async def chunks(self, organization_id: UUID, document_id: UUID) -> Sequence[KnowledgeChunk]:
        result = await self.session.execute(
            select(KnowledgeChunk)
            .where(
                KnowledgeChunk.organization_id == organization_id,
                KnowledgeChunk.document_id == document_id,
            )
            .order_by(KnowledgeChunk.position)
        )
        return result.scalars().all()

    async def delete_document(
        self, organization_id: UUID, document_id: UUID, actor_id: UUID
    ) -> None:
        async with self.transaction():
            document = await self.get_document(organization_id, document_id)
            await self.session.execute(
                delete(KnowledgeChunk).where(
                    KnowledgeChunk.organization_id == organization_id,
                    KnowledgeChunk.document_id == document.id,
                )
            )
            await self.documents.soft_delete(organization_id, document)
            await self.audit.log_event(
                action=AuditAction.KNOWLEDGE_DELETED,
                resource_type="knowledge_document",
                resource_id=str(document.id),
                organization_id=organization_id,
                user_id=actor_id,
            )

    async def search(
        self, organization_id: UUID, query: str, top_k: int | None = None
    ) -> list[SearchHit]:
        settings = get_settings()
        return await similarity_search(
            self.session,
            organization_id,
            get_embedder().embed([query])[0],
            top_k=top_k or settings.RAG_TOP_K,
            min_score=settings.RAG_MIN_SCORE,
        )

    async def answer(self, organization_id: UUID, question: str) -> AnswerResult:
        hits = await self.search(organization_id, question)
        return await answer_question(question, hits, self._llm or get_llm_provider())

    async def stats(self, organization_id: UUID) -> dict[str, int]:
        documents = (
            await self.session.execute(
                select(func.count())
                .select_from(KnowledgeDocument)
                .where(
                    KnowledgeDocument.organization_id == organization_id,
                    KnowledgeDocument.is_deleted == False,  # noqa: E712
                )
            )
        ).scalar_one()
        chunks = (
            await self.session.execute(
                select(func.count())
                .select_from(KnowledgeChunk)
                .where(KnowledgeChunk.organization_id == organization_id)
            )
        ).scalar_one()
        return {"documents": int(documents), "chunks": int(chunks)}
