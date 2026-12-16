"""Knowledge & Context Tools."""

from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.rag.context import build_lead_context
from app.services.knowledge_service import KnowledgeService
from app.tools.base import Tool, ToolContext, register_tool
from app.tools.crm import load_lead


class SearchKnowledgeArgs(BaseModel):
    query: str = Field(..., min_length=2, max_length=1000)
    top_k: int = Field(default=4, ge=1, le=10)


@register_tool
class SearchKnowledgeTool(Tool[SearchKnowledgeArgs]):
    name = "search_knowledge"
    description = "Semantic search over the workspace knowledge base (product docs, pricing, FAQs)."
    args_model = SearchKnowledgeArgs

    async def invoke(self, ctx: ToolContext, args: SearchKnowledgeArgs) -> dict[str, Any]:
        hits = await KnowledgeService(ctx.session).search(
            ctx.organization_id, args.query, args.top_k
        )
        return {
            "results": [
                {
                    "chunk_id": str(h.chunk_id),
                    "document_title": h.document_title,
                    "content": h.content,
                    "score": round(h.score, 4),
                }
                for h in hits
            ]
        }


class LeadContextArgs(BaseModel):
    lead_id: UUID
    query: str | None = Field(
        default=None, max_length=1000, description="Goal used to retrieve knowledge"
    )
    max_chars: int = Field(default=6000, ge=1000, le=40000)


@register_tool
class GetLeadContextTool(Tool[LeadContextArgs]):
    name = "get_lead_context"
    description = (
        "Build a prompt-ready briefing on a lead: profile, prior agent insights, recent "
        "conversation and relevant knowledge, within a character budget."
    )
    args_model = LeadContextArgs

    async def invoke(self, ctx: ToolContext, args: LeadContextArgs) -> dict[str, Any]:
        lead = await load_lead(ctx, args.lead_id)
        context = await build_lead_context(
            ctx.session, ctx.organization_id, lead, query=args.query, max_chars=args.max_chars
        )
        return context.as_dict()
