"""Lead Context Builder.

Assembles what an agent should know about a lead into one prompt-ready document,
within a character budget, in priority order:

1. **Profile** – who they are (always included).
2. **Insights** – what earlier agents concluded: enrichment, qualification, and the
   rolling conversation summary (long-term memory).
3. **Recent interactions** – the conversation itself, newest first, each truncated.
4. **Knowledge** – passages retrieved from the knowledge base for the current goal.

Lower-priority sections shrink first, so a long email thread can never push the
lead's identity or qualification out of the prompt.
"""

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.domain.enums import Channel, Direction, LeadStatus
from app.models.crm import Lead
from app.rag.chunking import estimate_tokens
from app.rag.embeddings import get_embedder
from app.rag.store import SearchHit, similarity_search
from app.repositories.crm_repository import InteractionRepository

INTERACTION_CHAR_LIMIT = 600


@dataclass
class LeadContext:
    text: str
    sources: list[SearchHit] = field(default_factory=list)
    interactions_included: int = 0
    interactions_total: int = 0
    truncated: bool = False

    @property
    def token_estimate(self) -> int:
        return estimate_tokens(self.text)

    def as_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "token_estimate": self.token_estimate,
            "interactions_included": self.interactions_included,
            "interactions_total": self.interactions_total,
            "truncated": self.truncated,
            "sources": [
                {
                    "chunk_id": str(s.chunk_id),
                    "document_id": str(s.document_id),
                    "document_title": s.document_title,
                    "score": round(s.score, 4),
                    "content": s.content,
                }
                for s in self.sources
            ],
        }


def _profile(lead: Lead) -> str:
    rows = [
        ("Name", lead.full_name),
        ("Title", lead.title),
        ("Company", lead.company),
        ("Email", lead.email),
        ("Website", lead.website),
        ("Source", lead.source),
        ("Status", LeadStatus(lead.status).value),
        ("Score", f"{lead.score}/100" if lead.score is not None else None),
    ]
    return "## Lead profile\n" + "\n".join(f"- {k}: {v}" for k, v in rows if v)


def _insights(lead: Lead) -> str:
    attrs = lead.attributes or {}
    lines: list[str] = []
    enrichment = attrs.get("enrichment") or {}
    if enrichment:
        parts = [
            f"{k.replace('_', ' ')}: {enrichment[k]}"
            for k in ("industry", "company_size", "seniority", "department", "persona")
            if enrichment.get(k)
        ]
        if parts:
            lines.append("- Enrichment: " + "; ".join(parts))
        if enrichment.get("summary"):
            lines.append(f"- Summary: {enrichment['summary']}")
    qualification = attrs.get("qualification") or {}
    if qualification:
        lines.append(
            f"- Qualification: score {qualification.get('score')}, "
            f"next action {qualification.get('recommended_next_action')}"
        )
        for reason in (qualification.get("reasons") or [])[:4]:
            lines.append(f"  - {reason}")
    summary = attrs.get("conversation_summary") or []
    if summary:
        lines.append("- Conversation memory:")
        lines.extend(f"  - {item}" for item in summary[-5:])
    return "## Insights from earlier analysis\n" + "\n".join(lines) if lines else ""


async def build_lead_context(
    session: AsyncSession,
    organization_id: UUID,
    lead: Lead,
    *,
    query: str | None = None,
    max_chars: int = 6000,
    max_interactions: int = 12,
) -> LeadContext:
    settings = get_settings()
    sections = [_profile(lead)]
    insights = _insights(lead)
    if insights:
        sections.append(insights)
    used = sum(len(s) + 2 for s in sections)

    interactions = await InteractionRepository(session).for_lead(
        organization_id, lead.id, limit=max_interactions
    )
    interaction_budget = int((max_chars - used) * 0.55)
    lines: list[str] = []
    for item in interactions:
        body = " ".join(item.body.split())
        if len(body) > INTERACTION_CHAR_LIMIT:
            body = body[:INTERACTION_CHAR_LIMIT].rstrip() + "…"
        when = item.occurred_at.strftime("%Y-%m-%d") if item.occurred_at else "?"
        subject = f" — {item.subject}" if item.subject else ""
        line = f"- [{when}] {Direction(item.direction).value} {Channel(item.channel).value}{subject}: {body}"
        if sum(len(x) + 1 for x in lines) + len(line) > interaction_budget:
            break
        lines.append(line)
    truncated = len(lines) < len(interactions)
    if lines:
        sections.append("## Recent interactions (newest first)\n" + "\n".join(lines))
    used = sum(len(s) + 2 for s in sections)

    sources: list[SearchHit] = []
    if query:
        hits = await similarity_search(
            session,
            organization_id,
            get_embedder().embed([query])[0],
            top_k=settings.RAG_TOP_K,
            min_score=settings.RAG_MIN_SCORE,
        )
        snippets: list[str] = []
        for i, hit in enumerate(hits, 1):
            snippet = f"[K{i}] ({hit.document_title}) {hit.content}"
            if used + sum(len(s) + 1 for s in snippets) + len(snippet) > max_chars:
                truncated = True
                break
            snippets.append(snippet)
            sources.append(hit)
        if snippets:
            sections.append("## Relevant knowledge\n" + "\n".join(snippets))

    return LeadContext(
        text="\n\n".join(sections),
        sources=sources,
        interactions_included=len(lines),
        interactions_total=len(interactions),
        truncated=truncated,
    )
