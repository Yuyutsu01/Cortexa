"""Knowledge Base & RAG Routes."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import WRITE_ROLES, TenantContext, get_db, get_tenant_context, require_roles
from app.rag.embeddings import get_embedder
from app.schemas.common import DataResponse, PaginatedResponse, PaginationMeta, PaginationParams
from app.schemas.knowledge import (
    AskRequest,
    AskResponse,
    DocumentCreate,
    DocumentDetail,
    DocumentRead,
    KnowledgeStats,
    SearchRequest,
    SearchResult,
)
from app.services.knowledge_service import KnowledgeService

router = APIRouter(prefix="/organizations/{organization_id}/knowledge", tags=["Knowledge & RAG"])


def _result(hit) -> SearchResult:  # type: ignore[no-untyped-def]
    return SearchResult(
        chunk_id=hit.chunk_id,
        document_id=hit.document_id,
        document_title=hit.document_title,
        position=hit.position,
        content=hit.content,
        score=round(hit.score, 4),
    )


@router.post(
    "/documents",
    response_model=DataResponse[DocumentRead],
    status_code=status.HTTP_201_CREATED,
    summary="Add Document",
)
async def add_document(
    request: DocumentCreate,
    tenant: TenantContext = Depends(require_roles(*WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[DocumentRead]:
    """Chunk, embed and index a document for retrieval."""
    document = await KnowledgeService(session).add_document(
        tenant.organization_id,
        tenant.current_user.id,
        request.title,
        request.content,
        request.source,
        request.metadata,
    )
    return DataResponse(data=DocumentRead.model_validate(document))


@router.get("/documents", response_model=PaginatedResponse[DocumentRead], summary="List Documents")
async def list_documents(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    tenant: TenantContext = Depends(get_tenant_context),
    session: AsyncSession = Depends(get_db),
) -> PaginatedResponse[DocumentRead]:
    docs, total = await KnowledgeService(session).list_documents(
        tenant.organization_id, PaginationParams(page=page, page_size=page_size)
    )
    return PaginatedResponse(
        data=[DocumentRead.model_validate(d) for d in docs],
        pagination=PaginationMeta.create(page=page, page_size=page_size, total_items=total),
    )


@router.get(
    "/documents/{document_id}", response_model=DataResponse[DocumentDetail], summary="Get Document"
)
async def get_document(
    document_id: UUID,
    tenant: TenantContext = Depends(get_tenant_context),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[DocumentDetail]:
    document = await KnowledgeService(session).get_document(tenant.organization_id, document_id)
    return DataResponse(data=DocumentDetail.model_validate(document))


@router.delete(
    "/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete Document"
)
async def delete_document(
    document_id: UUID,
    tenant: TenantContext = Depends(require_roles(*WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> None:
    await KnowledgeService(session).delete_document(
        tenant.organization_id, document_id, tenant.current_user.id
    )


@router.post("/search", response_model=DataResponse[list[SearchResult]], summary="Semantic Search")
async def search(
    request: SearchRequest,
    tenant: TenantContext = Depends(get_tenant_context),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[list[SearchResult]]:
    hits = await KnowledgeService(session).search(
        tenant.organization_id, request.query, request.top_k
    )
    return DataResponse(data=[_result(h) for h in hits])


@router.post("/ask", response_model=DataResponse[AskResponse], summary="Ask the Knowledge Base")
async def ask(
    request: AskRequest,
    tenant: TenantContext = Depends(get_tenant_context),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[AskResponse]:
    """Retrieval-augmented answer with citations to the passages used."""
    result = await KnowledgeService(session).answer(tenant.organization_id, request.question)
    return DataResponse(
        data=AskResponse(
            answer=result.answer,
            answerable=result.answerable,
            engine=result.engine,
            citations=[_result(c) for c in result.citations],
        )
    )


@router.get("/stats", response_model=DataResponse[KnowledgeStats], summary="Knowledge Base Stats")
async def stats(
    tenant: TenantContext = Depends(get_tenant_context),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[KnowledgeStats]:
    counts = await KnowledgeService(session).stats(tenant.organization_id)
    return DataResponse(data=KnowledgeStats(**counts, embedder=get_embedder().name))
