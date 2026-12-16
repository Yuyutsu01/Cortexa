"""Vector Store.

Nearest-neighbour search over ``knowledge_chunks``. On PostgreSQL this runs in the
database with pgvector's cosine-distance operator (served by an HNSW index); on
other dialects (SQLite in tests and lightweight dev) it computes exact cosine
similarity in Python over the tenant's chunks. Results are always tenant-scoped.
"""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.knowledge import KnowledgeChunk, KnowledgeDocument
from app.rag.embeddings import cosine


@dataclass(frozen=True)
class SearchHit:
    chunk_id: UUID
    document_id: UUID
    document_title: str
    position: int
    content: str
    score: float  # cosine similarity in [-1, 1]


async def similarity_search(
    session: AsyncSession,
    organization_id: UUID,
    query_vector: list[float],
    top_k: int = 5,
    min_score: float = 0.0,
) -> list[SearchHit]:
    base = (
        select(KnowledgeChunk, KnowledgeDocument.title)
        .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
        .where(
            KnowledgeChunk.organization_id == organization_id,
            KnowledgeDocument.organization_id == organization_id,
            KnowledgeDocument.is_deleted == False,  # noqa: E712
        )
    )
    dialect = session.bind.dialect.name if session.bind is not None else ""

    if dialect == "postgresql":
        from pgvector.sqlalchemy import Vector
        from sqlalchemy import Float, bindparam

        distance = KnowledgeChunk.embedding.op("<=>", return_type=Float)(
            bindparam("query_vector", query_vector, type_=Vector(len(query_vector)))
        )
        rows = (
            await session.execute(
                base.add_columns(distance.label("distance")).order_by(distance).limit(top_k)
            )
        ).all()
        hits = [
            SearchHit(
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                document_title=title,
                position=chunk.position,
                content=chunk.content,
                score=1.0 - float(dist),
            )
            for chunk, title, dist in rows
        ]
    else:
        rows = (await session.execute(base)).all()
        scored = [
            SearchHit(
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                document_title=title,
                position=chunk.position,
                content=chunk.content,
                score=cosine(query_vector, chunk.embedding),
            )
            for chunk, title in rows
        ]
        scored.sort(key=lambda h: h.score, reverse=True)
        hits = scored[:top_k]

    return [h for h in hits if h.score >= min_score]
