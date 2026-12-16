"""Chunking, embeddings, vector search, grounded answers and context budgeting."""

from uuid import uuid4

import pytest

from app.domain.enums import Channel, Direction
from app.llm.provider import HeuristicProvider
from app.models.crm import Interaction, Lead
from app.models.organization import Organization
from app.rag.answer import answer_question
from app.rag.chunking import chunk_text
from app.rag.context import build_lead_context
from app.rag.embeddings import HashingEmbedder, cosine
from app.services.knowledge_service import KnowledgeService

PRICING = (
    "Cortexa Pro costs $49 per seat per month, billed annually. "
    "The Enterprise plan adds SSO, audit exports and a dedicated success manager. "
    "Volume discounts start at 100 seats."
)
SECURITY = (
    "Cortexa is SOC 2 Type II certified. Customer data is encrypted at rest with AES-256 "
    "and in transit with TLS 1.3. Data residency is available in the EU and the US."
)


def test_chunks_are_bounded_ordered_and_overlapping() -> None:
    text = " ".join(f"Sentence number {i} talks about pipeline automation." for i in range(60))
    chunks = chunk_text(text, max_chars=300, overlap_chars=80)
    assert len(chunks) > 3
    assert all(len(c.content) <= 300 for c in chunks)
    assert [c.position for c in chunks] == list(range(len(chunks)))
    # The tail of each chunk is carried into the next for context continuity.
    assert chunks[0].content.split(". ")[-1].rstrip(".") in chunks[1].content


def test_chunking_empty_text() -> None:
    assert chunk_text("   ") == []


def test_hashing_embedder_is_deterministic_normalised_and_lexical() -> None:
    embedder = HashingEmbedder(384)
    a, b, c = embedder.embed(
        ["seat pricing per month", "monthly price per seat", "SOC 2 encryption at rest"]
    )
    assert embedder.embed(["seat pricing per month"])[0] == a
    assert abs(sum(x * x for x in a) - 1.0) < 1e-9
    assert cosine(a, b) > cosine(a, c)


async def make_org(factory) -> object:  # type: ignore[no-untyped-def]
    async with factory() as session:
        org = Organization(name="RAG Org", slug=f"rag-{uuid4().hex[:6]}")
        session.add(org)
        await session.commit()
        return org.id


@pytest.mark.asyncio
async def test_search_ranks_relevant_document_first_and_is_tenant_scoped(session_factory) -> None:  # type: ignore[no-untyped-def]
    org_id, other_org = await make_org(session_factory), await make_org(session_factory)
    async with session_factory() as session:
        service = KnowledgeService(session)
        await service.add_document(org_id, None, "Pricing", PRICING)
        await service.add_document(org_id, None, "Security", SECURITY)
        await service.add_document(other_org, None, "Other tenant pricing", PRICING)

    async with session_factory() as session:
        hits = await KnowledgeService(session).search(
            org_id, "how much does a seat cost per month?"
        )
        assert hits[0].document_title == "Pricing"
        assert {h.document_title for h in hits} <= {"Pricing", "Security"}

        security = await KnowledgeService(session).search(org_id, "is data encrypted? SOC 2?")
        assert security[0].document_title == "Security"


@pytest.mark.asyncio
async def test_grounded_answer_cites_sources(session_factory) -> None:  # type: ignore[no-untyped-def]
    org_id = await make_org(session_factory)
    async with session_factory() as session:
        await KnowledgeService(session).add_document(org_id, None, "Pricing", PRICING)
    async with session_factory() as session:
        service = KnowledgeService(session, llm=HeuristicProvider())
        result = await service.answer(org_id, "What does Cortexa Pro cost per seat?")
    assert result.answerable
    assert "$49" in result.answer
    assert [c.document_title for c in result.citations] == ["Pricing"]

    empty = await answer_question("anything", [], HeuristicProvider())
    assert not empty.answerable


@pytest.mark.asyncio
async def test_context_respects_budget_and_keeps_profile(session_factory) -> None:  # type: ignore[no-untyped-def]
    org_id = await make_org(session_factory)
    async with session_factory() as session:
        lead = Lead(
            organization_id=org_id,
            full_name="Priya Shah",
            email="priya@globex.com",
            title="Head of Sales",
            attributes={
                "qualification": {
                    "score": 81,
                    "recommended_next_action": "schedule_meeting",
                    "reasons": ["VP"],
                },
                "conversation_summary": ["2026-01-02: question — asked about SSO"],
            },
        )
        session.add(lead)
        await session.flush()
        for i in range(40):
            session.add(
                Interaction(
                    organization_id=org_id,
                    lead_id=lead.id,
                    channel=Channel.EMAIL,
                    direction=Direction.INBOUND,
                    subject=f"Message {i}",
                    body="We are evaluating vendors for pipeline automation. " * 20,
                )
            )
        await session.commit()
        await KnowledgeService(session).add_document(org_id, None, "Security", SECURITY)

    async with session_factory() as session:
        lead = await session.get(Lead, lead.id)
        context = await build_lead_context(
            session, org_id, lead, query="encryption SOC 2", max_chars=3000
        )
    assert len(context.text) <= 3200
    assert "Priya Shah" in context.text and "score 81" in context.text
    assert "asked about SSO" in context.text
    assert 0 < context.interactions_included < context.interactions_total
    assert context.truncated
