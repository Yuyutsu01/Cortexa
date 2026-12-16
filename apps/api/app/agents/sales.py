"""Sales Agents: the specialist members of the swarm.

Each agent does one job, uses only the tools it declares, and writes its conclusions
to the lead (``attributes``) so later agents, and people, can build on them.
"""

import re
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.agents.base import Agent, AgentContext, AgentResult, FatalAgentError, register_agent
from app.agents.common import (
    FREE_EMAIL_DOMAINS,
    as_json,
    company_from_domain,
    email_domain,
    first_name,
    keyword_hits,
    structured_or_heuristic,
    website_domain,
)
from app.domain.enums import LeadStatus
from app.models.organization import Organization
from app.models.user import User

QUALIFY_THRESHOLD = 55
EARLY_STAGES = {LeadStatus.NEW, LeadStatus.ENRICHED, LeadStatus.QUALIFIED, LeadStatus.UNQUALIFIED}


class LeadInput(BaseModel):
    lead_id: UUID = Field(..., description="Lead to work on")


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


async def org_name(ctx: AgentContext) -> str:
    org = await ctx.session.get(Organization, ctx.organization_id)
    return org.name if org else "our team"


async def sender_name(ctx: AgentContext) -> str:
    if ctx.task.created_by_user_id:
        user = await ctx.session.get(User, ctx.task.created_by_user_id)
        if user and user.full_name:
            return user.full_name
    return f"The {await org_name(ctx)} team"


# ----------------------------------------------------------------------------- enrichment

SENIORITY_RULES: list[tuple[str, str]] = [
    (
        r"\b(ceo|cto|cfo|coo|cro|cmo|cio|ciso|chief|founder|co-founder|owner|president|partner)\b",
        "executive",
    ),
    (r"\b(vp|svp|evp|vice president|head of)\b", "vp"),
    (r"\bdirector\b", "director"),
    (r"\b(manager|lead|principal)\b", "manager"),
    (
        r"\b(engineer|developer|analyst|specialist|associate|representative|coordinator|consultant)\b",
        "individual_contributor",
    ),
]
DEPARTMENT_RULES: list[tuple[str, str]] = [
    (r"\b(sales|revenue|business development|account)", "sales"),
    (r"\b(marketing|growth|brand|demand)", "marketing"),
    (
        r"\b(engineer|engineering|developer|technology|cto|it\b|infrastructure|devops)",
        "engineering",
    ),
    (r"\b(product)", "product"),
    (r"\b(finance|cfo|accounting|procurement)", "finance"),
    (r"\b(operations|coo|ops)\b", "operations"),
    (r"\b(people|hr|talent|recruit)", "people"),
    (r"\b(ceo|founder|president|owner)\b", "leadership"),
]
INDUSTRY_RULES: list[tuple[str, str]] = [
    (r"(bank|capital|financ|pay|invest|insur|fintech)", "Financial services"),
    (r"(health|med|clinic|pharma|bio|care)", "Healthcare"),
    (
        r"(soft|tech|cloud|data|\bai\b|labs|systems|digital|\.io\b|saas|cyber)",
        "Software & technology",
    ),
    (r"(retail|shop|store|commerce|fashion)", "Retail & e-commerce"),
    (r"(logistic|freight|shipping|transport|fleet)", "Logistics"),
    (r"(edu|school|universit|academy|learning)", "Education"),
    (r"(manufactur|industr|factory|steel|auto)", "Manufacturing"),
    (r"(media|studio|publish|news)", "Media"),
    (r"(consult|agency|advis)", "Professional services"),
]
PERSONA_BY_SENIORITY = {
    "executive": "economic_buyer",
    "vp": "economic_buyer",
    "director": "champion",
    "manager": "champion",
    "individual_contributor": "user",
    "unknown": "unknown",
}


class EnrichmentResult(BaseModel):
    company: str | None = Field(description="Company name, if known or clearly inferable")
    industry: str | None = Field(description="Industry, inferred only from the given data")
    company_size: Literal["1-10", "11-50", "51-200", "201-1000", "1000+", "unknown"]
    seniority: Literal[
        "executive", "vp", "director", "manager", "individual_contributor", "unknown"
    ]
    department: str | None
    persona: Literal["economic_buyer", "champion", "user", "unknown"]
    is_business_email: bool
    summary: str = Field(description="One sentence describing who this lead is")
    confidence: float = Field(
        description="0 to 1: how much of this is directly supported by the data"
    )


def _first_match(rules: list[tuple[str, str]], text: str, default: str | None) -> str | None:
    for pattern, label in rules:
        if re.search(pattern, text):
            return label
    return default


def heuristic_enrichment(lead: dict[str, Any]) -> EnrichmentResult:
    title = (lead.get("title") or "").lower()
    domain = website_domain(lead.get("website")) or email_domain(lead.get("email"))
    business_email = (
        bool(email_domain(lead.get("email")))
        and email_domain(lead.get("email")) not in FREE_EMAIL_DOMAINS
    )
    company = lead.get("company") or company_from_domain(domain)
    seniority = _first_match(SENIORITY_RULES, title, "unknown") or "unknown"
    department = _first_match(DEPARTMENT_RULES, title, None)
    industry = _first_match(INDUSTRY_RULES, f"{company or ''} {domain or ''}".lower(), None)
    persona = PERSONA_BY_SENIORITY[seniority]
    known = sum(
        x is not None and x != "unknown" for x in (company, industry, department, seniority)
    )
    who = lead.get("title") or "Contact"
    at = f" at {company}" if company else ""
    return EnrichmentResult(
        company=company,
        industry=industry,
        company_size="unknown",
        seniority=seniority,
        department=department,
        persona=persona,
        is_business_email=business_email,
        summary=f"{who}{at}" + (f" in {industry.lower()}" if industry else "") + ".",
        confidence=round(0.2 + 0.15 * known, 2),
    )


ENRICH_SYSTEM = (
    "You enrich B2B sales leads. Infer attributes strictly from the fields provided "
    "(name, title, email domain, company, website). Do not claim facts you cannot "
    "support; use 'unknown' or null and lower confidence instead."
)


@register_agent
class LeadEnrichmentAgent(Agent[LeadInput]):
    name = "lead_enrichment"
    title = "Lead Enrichment"
    description = (
        "Infers company, industry, seniority, department and buyer persona from a lead's profile."
    )
    input_model = LeadInput
    tools = ("get_lead", "update_lead")
    subject_type = "lead"

    async def run(self, ctx: AgentContext, payload: LeadInput) -> AgentResult:
        lead = await ctx.tools.call("get_lead", lead_id=payload.lead_id)
        profile = {
            k: lead[k] for k in ("full_name", "title", "email", "company", "website", "source")
        }
        result, engine = await structured_or_heuristic(
            ctx,
            system=ENRICH_SYSTEM,
            prompt=f"Lead profile:\n{as_json(profile)}",
            schema=EnrichmentResult,
            heuristic=lambda: heuristic_enrichment(lead),
            effort="low",
        )
        result.confidence = max(0.0, min(1.0, result.confidence))
        enrichment = result.model_dump() | {"engine": engine, "enriched_at": now_iso()}
        status = LeadStatus.ENRICHED if lead["status"] == LeadStatus.NEW.value else None
        await ctx.tools.call(
            "update_lead",
            lead_id=payload.lead_id,
            company=result.company,
            attributes={"enrichment": enrichment},
            status=status,
        )
        await ctx.log(
            f"Enriched lead ({engine})", seniority=result.seniority, industry=result.industry
        )
        return AgentResult.done(enrichment=enrichment)


# -------------------------------------------------------------------------- qualification

INTENT_KEYWORDS = {
    k: k
    for k in [
        "pricing",
        "price",
        "quote",
        "demo",
        "trial",
        "purchase",
        "buy",
        "proposal",
        "contract",
        "integration",
        "integrate",
        "evaluate",
        "evaluating",
        "rfp",
        "pilot",
        "replace",
        "migrate",
        "onboarding",
        "license",
        "licenses",
        "seats",
    ]
}
BUDGET_KEYWORDS = {
    "budget": "budget",
    "approved": "approved budget",
    "$": "price point",
    "usd": "price point",
    "eur": "price point",
    "per seat": "seat pricing",
    "seats": "seat count",
}
TIMELINE_KEYWORDS = {
    k: k
    for k in [
        "asap",
        "urgent",
        "this week",
        "this month",
        "next month",
        "this quarter",
        "next quarter",
        "deadline",
        "by end of",
        "soon",
        "q1",
        "q2",
        "q3",
        "q4",
    ]
}
NEGATIVE_KEYWORDS = {
    k: k
    for k in [
        "not interested",
        "unsubscribe",
        "no budget",
        "stop emailing",
        "remove me",
        "not a fit",
        "no longer",
        "do not contact",
    ]
}
MEETING_KEYWORDS = {
    k: k
    for k in [
        "demo",
        "call",
        "meeting",
        "meet",
        "schedule",
        "calendar",
        "chat next week",
        "walkthrough",
    ]
}
AUTHORITY_POINTS = {
    "executive": 25,
    "vp": 22,
    "director": 18,
    "manager": 12,
    "individual_contributor": 6,
    "unknown": 8,
}


class BantSignal(BaseModel):
    score: int = Field(description="0-25 strength of this signal")
    evidence: str = Field(description="What in the data supports it, or 'none'")


class QualificationResult(BaseModel):
    score: int = Field(description="Overall lead score 0-100")
    budget: BantSignal
    authority: BantSignal
    need: BantSignal
    timeline: BantSignal
    reasons: list[str] = Field(description="2-5 short reasons for the score")
    recommended_next_action: Literal["schedule_meeting", "send_follow_up", "nurture", "disqualify"]


def _text_of(interactions: list[dict[str, Any]], inbound_only: bool = True) -> str:
    return " \n".join(
        f"{i.get('subject') or ''} {i.get('body') or ''}"
        for i in interactions
        if not inbound_only or i.get("direction") != "outbound"
    )


def heuristic_qualification(
    lead: dict[str, Any], interactions: list[dict[str, Any]]
) -> QualificationResult:
    enrichment = (lead.get("attributes") or {}).get("enrichment") or heuristic_enrichment(
        lead
    ).model_dump()
    text = _text_of(interactions)
    seniority = enrichment.get("seniority") or "unknown"

    authority = AUTHORITY_POINTS.get(seniority, 8)
    intents = keyword_hits(text, INTENT_KEYWORDS)
    need = min(30, 6 * len(set(intents)))
    budget_hits = keyword_hits(text, BUDGET_KEYWORDS)
    budget = min(20, 8 * len(set(budget_hits)))
    timeline_hits = keyword_hits(text, TIMELINE_KEYWORDS)
    timeline = 0 if not timeline_hits else min(20, 15 + 5 * (len(set(timeline_hits)) - 1))
    negatives = keyword_hits(text, NEGATIVE_KEYWORDS)
    fit = (6 if enrichment.get("is_business_email") else 0) + (
        4 if lead.get("company") or enrichment.get("company") else 0
    )
    inbound = sum(1 for i in interactions if i.get("direction") == "inbound")
    engagement = min(9, 3 * inbound)

    score = authority + need + budget + timeline + fit + engagement - (40 if negatives else 0)
    score = max(0, min(100, score))

    reasons = [f"Seniority '{seniority}' (+{authority})"]
    if intents:
        reasons.append(f"Buying signals: {', '.join(sorted(set(intents))[:5])} (+{need})")
    if budget_hits:
        reasons.append(f"Budget mentioned: {', '.join(sorted(set(budget_hits)))} (+{budget})")
    if timeline_hits:
        reasons.append(f"Timeline: {', '.join(sorted(set(timeline_hits)))} (+{timeline})")
    if fit:
        reasons.append(f"Company fit signals (+{fit})")
    if engagement:
        reasons.append(f"{inbound} inbound touchpoint(s) (+{engagement})")
    if negatives:
        reasons.append(f"Negative signal: {', '.join(sorted(set(negatives)))} (-40)")
    if not intents and not interactions:
        reasons.append("No conversation history yet")

    wants_meeting = bool(keyword_hits(text, MEETING_KEYWORDS))
    if negatives:
        action = "disqualify"
    elif score >= 70 and (wants_meeting or timeline_hits):
        action = "schedule_meeting"
    elif score >= QUALIFY_THRESHOLD:
        action = "send_follow_up"
    else:
        action = "nurture"

    def signal(points: int, hits: list[str]) -> BantSignal:
        return BantSignal(score=min(25, points), evidence=", ".join(sorted(set(hits))) or "none")

    return QualificationResult(
        score=score,
        budget=signal(budget, budget_hits),
        authority=BantSignal(score=min(25, authority), evidence=f"seniority: {seniority}"),
        need=signal(need, intents),
        timeline=signal(timeline, timeline_hits),
        reasons=reasons,
        recommended_next_action=action,
    )


QUALIFY_SYSTEM = (
    "You are a B2B sales qualification analyst. Score the lead 0-100 using BANT "
    "(budget, authority, need, timeline) from the profile, enrichment, and conversation. "
    f"A lead with score >= {QUALIFY_THRESHOLD} is sales-ready. Cite concrete evidence; "
    "missing information lowers the score, it is never assumed. Recommend disqualify only "
    "for explicit disinterest or clear lack of fit."
)


@register_agent
class LeadQualificationAgent(Agent[LeadInput]):
    name = "lead_qualification"
    title = "Lead Qualification"
    description = "Scores a lead 0-100 with BANT evidence and recommends the next best action."
    input_model = LeadInput
    tools = ("get_lead", "list_interactions", "update_lead")
    subject_type = "lead"

    async def run(self, ctx: AgentContext, payload: LeadInput) -> AgentResult:
        lead = await ctx.tools.call("get_lead", lead_id=payload.lead_id)
        interactions = (
            await ctx.tools.call("list_interactions", lead_id=payload.lead_id, limit=20)
        )["interactions"]
        result, engine = await structured_or_heuristic(
            ctx,
            system=QUALIFY_SYSTEM,
            prompt=(
                f"Lead:\n{as_json({k: v for k, v in lead.items() if k != 'id'})}\n\n"
                f"Interactions (newest first):\n{as_json(interactions)}"
            ),
            schema=QualificationResult,
            heuristic=lambda: heuristic_qualification(lead, interactions),
        )
        result.score = max(0, min(100, result.score))
        qualified = (
            result.score >= QUALIFY_THRESHOLD and result.recommended_next_action != "disqualify"
        )
        qualification = result.model_dump() | {
            "qualified": qualified,
            "engine": engine,
            "qualified_at": now_iso(),
        }
        status = None
        if LeadStatus(lead["status"]) in EARLY_STAGES:
            status = LeadStatus.QUALIFIED if qualified else LeadStatus.UNQUALIFIED
        await ctx.tools.call(
            "update_lead",
            lead_id=payload.lead_id,
            score=result.score,
            score_reason="; ".join(result.reasons)[:4000],
            attributes={"qualification": qualification},
            status=status,
        )
        await ctx.log(
            f"Scored {result.score}/100 ({engine})", next_action=result.recommended_next_action
        )
        return AgentResult.done(qualification=qualification)


# ------------------------------------------------------------------ conversation analysis

POSITIVE_WORDS = {
    w: w
    for w in [
        "great",
        "thanks",
        "thank",
        "interested",
        "love",
        "excited",
        "perfect",
        "happy",
        "keen",
        "glad",
        "helpful",
        "impressed",
    ]
}
NEGATIVE_WORDS = {
    w: w
    for w in [
        "unfortunately",
        "issue",
        "problem",
        "expensive",
        "disappointed",
        "frustrated",
        "cancel",
        "concern",
        "confusing",
        "worried",
    ]
}
OBJECTION_PATTERNS = [
    "too expensive",
    "expensive",
    "over budget",
    "already use",
    "competitor",
    "not sure",
    "concern",
    "security",
    "compliance",
    "too complex",
    "lock-in",
]
SUPPORT_WORDS = {w: w for w in ["help", "issue", "error", "bug", "login", "broken", "outage"]}
URGENT_WORDS = {
    w: w for w in ["asap", "urgent", "today", "tomorrow", "this week", "deadline", "immediately"]
}


class ConversationInsight(BaseModel):
    intent: Literal[
        "purchase_intent",
        "meeting_request",
        "question",
        "objection",
        "not_interested",
        "support",
        "other",
    ]
    sentiment: float = Field(description="-1 (very negative) to 1 (very positive)")
    urgency: Literal["low", "medium", "high"]
    summary: str = Field(description="One-sentence summary of what the lead said")
    questions: list[str]
    objections: list[str]
    requests_meeting: bool


class ConversationInput(BaseModel):
    lead_id: UUID
    interaction_id: UUID | None = Field(
        default=None, description="Defaults to the latest inbound message"
    )


def heuristic_conversation(text: str) -> ConversationInsight:
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]
    questions = [s for s in sentences if s.endswith("?")][:5]
    objections = [s for s in sentences if any(p in s.lower() for p in OBJECTION_PATTERNS)][:5]
    pos = len(keyword_hits(text, POSITIVE_WORDS))
    neg = len(keyword_hits(text, NEGATIVE_WORDS))
    negatives = keyword_hits(text, NEGATIVE_KEYWORDS)
    meeting = bool(keyword_hits(text, MEETING_KEYWORDS))
    buying = bool(
        keyword_hits(
            text,
            {
                k: k
                for k in [
                    "pricing",
                    "price",
                    "quote",
                    "buy",
                    "purchase",
                    "contract",
                    "proposal",
                    "license",
                ]
            },
        )
    )
    if negatives:
        intent = "not_interested"
    elif meeting:
        intent = "meeting_request"
    elif buying:
        intent = "purchase_intent"
    elif objections:
        intent = "objection"
    elif questions:
        intent = "question"
    elif keyword_hits(text, SUPPORT_WORDS):
        intent = "support"
    else:
        intent = "other"
    urgency = (
        "high"
        if keyword_hits(text, URGENT_WORDS)
        else ("medium" if questions or meeting else "low")
    )
    summary = sentences[0][:200] if sentences else "(empty message)"
    return ConversationInsight(
        intent=intent,
        sentiment=round((pos - neg - (2 if negatives else 0)) / (pos + neg + 1), 2),
        urgency=urgency,
        summary=summary,
        questions=questions,
        objections=objections,
        requests_meeting=meeting,
    )


CONVERSATION_SYSTEM = (
    "You analyse messages from sales prospects. Classify intent, sentiment, urgency, and "
    "extract their explicit questions and objections verbatim or near-verbatim. Do not "
    "infer intent that the message does not express."
)


@register_agent
class ConversationAnalysisAgent(Agent[ConversationInput]):
    name = "conversation_analysis"
    title = "Conversation Analysis"
    description = (
        "Reads a lead's latest inbound message: intent, sentiment, urgency, questions and "
        "objections. Maintains the lead's long-term conversation memory."
    )
    input_model = ConversationInput
    tools = ("get_lead", "list_interactions", "update_lead")
    subject_type = "lead"

    async def run(self, ctx: AgentContext, payload: ConversationInput) -> AgentResult:
        lead = await ctx.tools.call("get_lead", lead_id=payload.lead_id)
        interactions = (
            await ctx.tools.call("list_interactions", lead_id=payload.lead_id, limit=20)
        )["interactions"]
        target = None
        if payload.interaction_id:
            target = next((i for i in interactions if i["id"] == str(payload.interaction_id)), None)
        else:
            target = next((i for i in interactions if i["direction"] == "inbound"), None)
        if target is None:
            raise FatalAgentError("No inbound message to analyse")

        text = f"{target.get('subject') or ''}\n{target['body']}".strip()
        result, engine = await structured_or_heuristic(
            ctx,
            system=CONVERSATION_SYSTEM,
            prompt=f"Lead: {lead['full_name']} ({lead.get('title') or 'unknown title'}, {lead.get('company') or 'unknown company'})\n\nMessage:\n{text}",
            schema=ConversationInsight,
            heuristic=lambda: heuristic_conversation(text),
            effort="low",
        )
        result.sentiment = max(-1.0, min(1.0, result.sentiment))
        insight = result.model_dump() | {
            "interaction_id": target["id"],
            "engine": engine,
            "analyzed_at": now_iso(),
        }
        memory = list((lead.get("attributes") or {}).get("conversation_summary") or [])
        day = (target.get("occurred_at") or now_iso())[:10]
        memory.append(f"{day}: {result.intent.replace('_', ' ')} — {result.summary}")
        status = LeadStatus.LOST if result.intent == "not_interested" else None
        await ctx.tools.call(
            "update_lead",
            lead_id=payload.lead_id,
            attributes={"conversation": insight, "conversation_summary": memory[-10:]},
            status=status,
        )
        await ctx.log(f"Message classified as {result.intent} ({engine})", urgency=result.urgency)
        return AgentResult.done(insight=insight)


# ------------------------------------------------------------------------------ follow-up


class FollowUpInput(BaseModel):
    lead_id: UUID
    goal: str | None = Field(
        default=None, max_length=500, description="What the message should achieve"
    )


class FollowUpDraft(BaseModel):
    subject: str
    body: str = Field(description="Plain-text email body, under 180 words, signed by the sender")
    rationale: str = Field(description="Why this message, in one sentence")
    knowledge_used: list[int] = Field(
        description="Numbers of the [K#] knowledge passages relied on"
    )


FOLLOW_UP_SYSTEM = (
    "You write concise, personal B2B sales follow-up emails. Use the lead briefing: refer to "
    "what they actually said, answer their questions using only the provided knowledge "
    "passages (cite them in knowledge_used), and end with one clear call to action. Never "
    "invent pricing, discounts, features, or customer names. No placeholders like [Name]."
)


def heuristic_follow_up(
    lead: dict[str, Any], context: dict[str, Any], org: str, sender: str, goal: str | None
) -> FollowUpDraft:
    attrs = lead.get("attributes") or {}
    conversation = attrs.get("conversation") or {}
    qualification = attrs.get("qualification") or {}
    sources = context.get("sources") or []
    name = first_name(lead["full_name"])

    last_subject = None
    for line in context.get("text", "").splitlines():
        if line.startswith("- [") and " inbound " in line and " — " in line:
            last_subject = line.split(" — ", 1)[1].split(":", 1)[0].strip()
            break
    subject = (
        f"Re: {last_subject}"
        if last_subject
        else f"Following up — {org} for {lead.get('company') or name}"
    )

    paragraphs = [f"Hi {name},"]
    if conversation.get("summary"):
        paragraphs.append(
            f"Thanks for getting in touch — I read your note: “{conversation['summary']}”"
        )
    else:
        paragraphs.append(f"Thanks for your interest in {org}. I wanted to follow up personally.")
    used: list[int] = []
    if sources:
        snippet = re.split(r"(?<=[.!?])\s+", sources[0]["content"])
        paragraphs.append(" ".join(snippet[:2])[:400])
        used.append(1)
    for question in (conversation.get("questions") or [])[:1]:
        paragraphs.append(
            f"On your question — “{question}” — I'll make sure we cover it in detail."
        )
    if goal:
        paragraphs.append(goal.rstrip(".") + ".")
    if qualification.get("recommended_next_action") == "schedule_meeting" or conversation.get(
        "requests_meeting"
    ):
        paragraphs.append(
            "Would you be open to a 30-minute call this week? I can send over a few times."
        )
    else:
        paragraphs.append("Would it help if I sent a short overview tailored to your team?")
    paragraphs.append(f"Best regards,\n{sender}")
    return FollowUpDraft(
        subject=subject[:200],
        body="\n\n".join(paragraphs),
        rationale="Template follow-up referencing the lead's latest message and top knowledge match.",
        knowledge_used=used,
    )


@register_agent
class FollowUpAgent(Agent[FollowUpInput]):
    name = "follow_up"
    title = "Follow-up Writer"
    description = (
        "Drafts a personalised follow-up email grounded in the lead's conversation and the "
        "knowledge base. The draft waits in the outbox for human approval."
    )
    input_model = FollowUpInput
    tools = ("get_lead", "get_lead_context", "draft_message")
    subject_type = "lead"

    async def run(self, ctx: AgentContext, payload: FollowUpInput) -> AgentResult:
        lead = await ctx.tools.call("get_lead", lead_id=payload.lead_id)
        if not lead.get("email"):
            raise FatalAgentError("Lead has no email address to follow up on")
        attrs = lead.get("attributes") or {}
        conversation = attrs.get("conversation") or {}
        query = (
            " ".join(
                filter(
                    None,
                    [
                        payload.goal,
                        *(conversation.get("questions") or []),
                        *(conversation.get("objections") or []),
                        conversation.get("summary"),
                    ],
                )
            )
            or f"{lead.get('company') or ''} {lead.get('title') or ''} product overview benefits"
        )
        context = await ctx.tools.call("get_lead_context", lead_id=payload.lead_id, query=query)
        org, sender = await org_name(ctx), await sender_name(ctx)

        draft, engine = await structured_or_heuristic(
            ctx,
            system=FOLLOW_UP_SYSTEM,
            prompt=(
                f"You are writing on behalf of {sender} at {org}.\n"
                f"Goal: {payload.goal or 'move the conversation forward'}\n\n"
                f"Lead briefing:\n{context['text']}"
            ),
            schema=FollowUpDraft,
            heuristic=lambda: heuristic_follow_up(lead, context, org, sender, payload.goal),
        )
        message = await ctx.tools.call(
            "draft_message",
            lead_id=payload.lead_id,
            subject=draft.subject[:255],
            body=draft.body,
            purpose="follow_up",
        )
        sources = context.get("sources") or []
        cited = [
            sources[n - 1]["document_title"] for n in draft.knowledge_used if 1 <= n <= len(sources)
        ]
        await ctx.log(
            f"Drafted follow-up ({engine}); awaiting approval", message_id=message["message_id"]
        )
        return AgentResult.done(
            message_id=message["message_id"],
            subject=draft.subject,
            rationale=draft.rationale,
            knowledge_cited=cited,
            engine=engine,
        )


# ------------------------------------------------------------------------------- meetings


class MeetingInput(BaseModel):
    lead_id: UUID
    duration_minutes: int = Field(default=30, ge=15, le=120)
    timezone: str = Field(default="UTC", description="IANA timezone for proposed slots")


class MeetingInvite(BaseModel):
    subject: str
    body: str = Field(description="Short email proposing the listed times, signed by the sender")


MEETING_SYSTEM = (
    "You write short, friendly emails proposing meeting times to a sales prospect. List "
    "exactly the provided time slots, ask them to pick one or suggest another, and keep it "
    "under 120 words. No placeholders."
)


@register_agent
class MeetingSchedulerAgent(Agent[MeetingInput]):
    name = "meeting_scheduler"
    title = "Meeting Scheduler"
    description = "Finds open business-hour slots and drafts an email proposing them."
    input_model = MeetingInput
    tools = ("get_lead", "find_meeting_slots", "draft_message")
    subject_type = "lead"

    async def run(self, ctx: AgentContext, payload: MeetingInput) -> AgentResult:
        lead = await ctx.tools.call("get_lead", lead_id=payload.lead_id)
        if not lead.get("email"):
            raise FatalAgentError("Lead has no email address to send an invite to")
        timezone = (lead.get("attributes") or {}).get("timezone") or payload.timezone
        slots = (
            await ctx.tools.call(
                "find_meeting_slots",
                count=3,
                duration_minutes=payload.duration_minutes,
                timezone=timezone,
            )
        )["slots"]
        org, sender = await org_name(ctx), await sender_name(ctx)
        slot_lines = "\n".join(f"• {s['label']}" for s in slots)

        def heuristic() -> MeetingInvite:
            return MeetingInvite(
                subject=f"{payload.duration_minutes} minutes with {org}?",
                body=(
                    f"Hi {first_name(lead['full_name'])},\n\n"
                    f"Would any of these work for a {payload.duration_minutes}-minute call?\n\n"
                    f"{slot_lines}\n\nIf none suit, just reply with a time that does.\n\n"
                    f"Best regards,\n{sender}"
                ),
            )

        invite, engine = await structured_or_heuristic(
            ctx,
            system=MEETING_SYSTEM,
            prompt=(
                f"Sender: {sender} at {org}\nRecipient: {lead['full_name']} ({lead.get('company') or ''})\n"
                f"Duration: {payload.duration_minutes} minutes\nSlots:\n{slot_lines}"
            ),
            schema=MeetingInvite,
            heuristic=heuristic,
            effort="low",
        )
        message = await ctx.tools.call(
            "draft_message",
            lead_id=payload.lead_id,
            subject=invite.subject[:255],
            body=invite.body,
            purpose="meeting",
        )
        await ctx.log(f"Proposed {len(slots)} slots ({engine}); awaiting approval")
        return AgentResult.done(message_id=message["message_id"], slots=slots, engine=engine)


# --------------------------------------------------------------------------- orchestrator

DEAL_SIZE_ESTIMATE = {
    "1-10": 2000,
    "11-50": 8000,
    "51-200": 24000,
    "201-1000": 60000,
    "1000+": 150000,
}


class PipelineInput(BaseModel):
    lead_id: UUID
    auto_follow_up: bool = Field(default=True, description="Draft outreach for qualified leads")


def _child_outputs(children: list[Any], agent_type: str) -> dict[str, Any]:
    for child in reversed(children):
        if child.agent_type == agent_type:
            return {
                "status": child.status.value,
                "output": child.output or {},
                "error": child.error,
            }
    return {"status": "missing", "output": {}, "error": None}


@register_agent
class LeadPipelineAgent(Agent[PipelineInput]):
    """Swarm orchestrator: runs the lead playbook as a sequence of child agents."""

    name = "lead_pipeline"
    title = "Lead Pipeline Orchestrator"
    description = (
        "Coordinates the swarm for one lead: enrichment, then qualification, then (if "
        "qualified) a deal, a follow-up draft and, when buying signals are strong, a meeting "
        "proposal. Unqualified leads are routed to nurture."
    )
    input_model = PipelineInput
    tools = ("get_lead", "upsert_deal_for_lead", "log_interaction")
    subject_type = "lead"

    async def run(self, ctx: AgentContext, payload: PipelineInput) -> AgentResult:
        stage = ctx.state.get("stage", "start")
        lead_ref = {"lead_id": str(payload.lead_id)}

        if stage == "start":
            await ctx.tools.call("get_lead", lead_id=payload.lead_id)  # fail fast if missing
            await ctx.spawn("lead_enrichment", lead_ref)
            ctx.set_state(stage="enriching")
            return AgentResult.wait(stage="enriching")

        children = await ctx.children()
        if stage == "enriching":
            enrichment = _child_outputs(children, "lead_enrichment")
            warnings = (
                []
                if enrichment["status"] == "succeeded"
                else [f"Enrichment {enrichment['status']}: {enrichment['error']}"]
            )
            await ctx.spawn("lead_qualification", lead_ref)
            ctx.set_state(stage="qualifying", warnings=warnings)
            return AgentResult.wait(stage="qualifying")

        if stage == "qualifying":
            result = _child_outputs(children, "lead_qualification")
            if result["status"] != "succeeded":
                raise FatalAgentError(f"Qualification {result['status']}: {result['error']}")
            qualification = result["output"].get("qualification", {})
            lead = await ctx.tools.call("get_lead", lead_id=payload.lead_id)
            actions: list[str] = []
            if qualification.get("qualified"):
                size = ((lead.get("attributes") or {}).get("enrichment") or {}).get(
                    "company_size", "unknown"
                )
                deal = await ctx.tools.call(
                    "upsert_deal_for_lead",
                    lead_id=payload.lead_id,
                    stage="qualification",
                    amount=str(DEAL_SIZE_ESTIMATE.get(size, 10000)),
                )
                actions.append("deal_created" if deal["created"] else "deal_updated")
                if payload.auto_follow_up and lead.get("email"):
                    await ctx.spawn("follow_up", lead_ref)
                    actions.append("follow_up")
                    if qualification.get("recommended_next_action") == "schedule_meeting":
                        await ctx.spawn("meeting_scheduler", lead_ref)
                        actions.append("meeting_scheduler")
            else:
                await ctx.tools.call(
                    "log_interaction",
                    lead_id=payload.lead_id,
                    body=(
                        f"Routed to nurture by the lead pipeline (score {qualification.get('score')}). "
                        + "; ".join(qualification.get("reasons", [])[:3])
                    ),
                )
                actions.append("nurture")
            ctx.set_state(stage="acting", actions=actions, score=qualification.get("score"))
            if any(a in actions for a in ("follow_up", "meeting_scheduler")):
                return AgentResult.wait(stage="acting", actions=actions)
            stage = "acting"

        lead = await ctx.tools.call("get_lead", lead_id=payload.lead_id)
        drafts = [
            c.output.get("message_id")
            for c in children
            if c.agent_type in ("follow_up", "meeting_scheduler")
            and c.output
            and c.output.get("message_id")
        ]
        failed = [c.agent_type for c in children if c.status.value == "failed"]
        return AgentResult.done(
            stage="complete",
            lead_status=lead["status"],
            score=lead.get("score"),
            actions=ctx.state.get("actions", []),
            drafts_awaiting_approval=drafts,
            warnings=ctx.state.get("warnings", []) + [f"{a} failed" for a in failed],
        )
