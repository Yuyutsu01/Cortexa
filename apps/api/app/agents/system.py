"""System Agents: message delivery, CRM synchronisation, and revenue insights.

Delivery and sync agents talk to the outside world, so they run as retryable tasks:
transient failures back off and retry; permanent ones are recorded on the message or
integration so people can see and fix them.
"""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.agents.base import (
    Agent,
    AgentContext,
    AgentResult,
    FatalAgentError,
    RetryableAgentError,
    register_agent,
)
from app.agents.common import as_json, structured_or_heuristic
from app.domain.enums import (
    Channel,
    Direction,
    IntegrationStatus,
    LeadStatus,
    MessageStatus,
)
from app.integrations.adapters import (
    CHANNEL_INTEGRATIONS,
    DeliveryError,
    deliver_message,
    post_signed_json,
)
from app.integrations.outbox import queue_crm_sync
from app.models.crm import Interaction, Lead
from app.models.integration import Integration, OutboundMessage
from app.tools.crm import lead_to_dict

CONTACTABLE = {LeadStatus.NEW, LeadStatus.ENRICHED, LeadStatus.QUALIFIED}


class MessageInput(BaseModel):
    message_id: UUID


async def resolve_integration(ctx: AgentContext, message: OutboundMessage) -> Integration | None:
    if message.integration_id:
        integration = await ctx.session.get(Integration, message.integration_id)
        if integration and integration.organization_id == ctx.organization_id:
            return integration
        return None
    kinds = CHANNEL_INTEGRATIONS.get(Channel(message.channel), ())
    result = await ctx.session.execute(
        select(Integration).where(
            Integration.organization_id == ctx.organization_id,
            Integration.status == IntegrationStatus.ACTIVE,
            Integration.type.in_(list(kinds)),
        )
    )
    candidates = result.scalars().all()
    # Prefer a real channel over the sandbox when both exist.
    candidates = sorted(candidates, key=lambda i: kinds.index(i.type))
    return candidates[0] if candidates else None


@register_agent
class MessageDeliveryAgent(Agent[MessageInput]):
    name = "message_delivery"
    title = "Message Delivery"
    description = "Delivers an approved outbound message through the matching channel integration."
    input_model = MessageInput

    async def run(self, ctx: AgentContext, payload: MessageInput) -> AgentResult:
        message = await ctx.session.get(OutboundMessage, payload.message_id)
        if message is None or message.organization_id != ctx.organization_id:
            raise FatalAgentError("Message not found")
        if message.status == MessageStatus.SENT:
            return AgentResult.done(delivered=True, already_sent=True)
        if message.status != MessageStatus.APPROVED:
            raise FatalAgentError(f"Message is {MessageStatus(message.status).value}, not approved")

        integration = await resolve_integration(ctx, message)
        if integration is None:
            return await self._give_up(
                ctx,
                message,
                f"No active integration can deliver {Channel(message.channel).value} messages",
            )

        try:
            delivery = await deliver_message(integration, message)
        except DeliveryError as exc:
            final_attempt = ctx.task.attempts >= ctx.task.max_attempts
            if exc.permanent or final_attempt:
                return await self._give_up(ctx, message, str(exc), integration)
            raise RetryableAgentError(str(exc)) from exc

        now = datetime.now(UTC)
        message.status = MessageStatus.SENT
        message.sent_at = now
        message.error = None
        message.integration_id = integration.id
        message.delivery = delivery | {"integration": integration.name}
        integration.event_count += 1
        integration.last_event_at = now
        integration.last_error = None

        if message.lead_id:
            lead = await ctx.session.get(Lead, message.lead_id)
            if lead is not None:
                lead.last_contacted_at = now
                previous = LeadStatus(lead.status)
                if previous in CONTACTABLE:
                    lead.status = LeadStatus.CONTACTED
                    await ctx.session.flush()
                    await queue_crm_sync(
                        ctx.session,
                        ctx.organization_id,
                        "lead.status_changed",
                        {"lead": lead_to_dict(lead), "previous_status": previous.value},
                        subject_type="lead",
                        subject_id=str(lead.id),
                    )
                ctx.session.add(
                    Interaction(
                        organization_id=ctx.organization_id,
                        lead_id=lead.id,
                        channel=message.channel,
                        direction=Direction.OUTBOUND,
                        subject=message.subject,
                        body=message.body,
                        occurred_at=now,
                        meta={
                            "outbound_message_id": str(message.id),
                            "adapter": delivery.get("adapter"),
                        },
                    )
                )
        await ctx.log(f"Delivered via {integration.name}", adapter=delivery.get("adapter"))
        return AgentResult.done(delivered=True, integration=integration.name, delivery=delivery)

    async def _give_up(
        self,
        ctx: AgentContext,
        message: OutboundMessage,
        error: str,
        integration: Integration | None = None,
    ) -> AgentResult:
        message.status = MessageStatus.FAILED
        message.error = error
        if integration is not None:
            integration.last_error = error
        await ctx.log(f"Delivery failed permanently: {error}")
        return AgentResult.done(delivered=False, error=error)


class CrmSyncInput(BaseModel):
    integration_id: UUID
    event: str = Field(..., max_length=100)
    payload: dict[str, Any] = Field(default_factory=dict)


@register_agent
class CrmSyncAgent(Agent[CrmSyncInput]):
    name = "crm_sync"
    title = "CRM Sync"
    description = "Pushes lead and deal changes to an external CRM as signed webhook events."
    input_model = CrmSyncInput

    async def run(self, ctx: AgentContext, payload: CrmSyncInput) -> AgentResult:
        integration = await ctx.session.get(Integration, payload.integration_id)
        if integration is None or integration.organization_id != ctx.organization_id:
            raise FatalAgentError("Integration not found")
        if integration.status != IntegrationStatus.ACTIVE:
            return AgentResult.done(skipped=True, reason="integration disabled")
        event = {
            "event": payload.event,
            "organization_id": str(ctx.organization_id),
            "occurred_at": datetime.now(UTC).isoformat(),
            "task_id": str(ctx.task.id),
            "data": payload.payload,
        }
        try:
            result = await post_signed_json(integration, event)
        except DeliveryError as exc:
            if exc.permanent or ctx.task.attempts >= ctx.task.max_attempts:
                integration.last_error = str(exc)
                await ctx.log(f"CRM sync failed: {exc}")
                return AgentResult.done(delivered=False, error=str(exc))
            raise RetryableAgentError(str(exc)) from exc
        integration.event_count += 1
        integration.last_event_at = datetime.now(UTC)
        integration.last_error = None
        return AgentResult.done(delivered=True, event=payload.event, **result)


class NoInput(BaseModel):
    pass


class RevenueInsights(BaseModel):
    headline: str = Field(description="One-sentence state of the pipeline")
    highlights: list[str]
    risks: list[str]
    recommendations: list[str] = Field(description="Concrete next actions for the sales team")


def heuristic_insights(snapshot: dict[str, Any]) -> RevenueInsights:
    currency = snapshot["currency"]
    open_amount = snapshot["open_pipeline_amount"]
    forecast = snapshot["weighted_forecast"]
    highlights: list[str] = []
    risks: list[str] = []
    recs: list[str] = []
    open_deals = sum(p["count"] for p in snapshot["pipeline"] if p["stage"] not in ("won", "lost"))
    headline = (
        f"{open_deals} open deal(s) worth {currency} {open_amount:,.0f}, "
        f"weighted forecast {currency} {forecast:,.0f}."
    )
    if snapshot["won_count_90d"]:
        highlights.append(
            f"Won {snapshot['won_count_90d']} deal(s) for {currency} {snapshot['won_amount_90d']:,.0f} in 90 days."
        )
    if snapshot["win_rate"] is not None:
        rate = snapshot["win_rate"] * 100
        (highlights if rate >= 30 else risks).append(
            f"Win rate is {rate:.0f}% over the last 90 days."
        )
    closing = snapshot["closing_next_30d"]
    if closing["count"]:
        highlights.append(
            f"{closing['count']} deal(s) worth {currency} {closing['amount']:,.0f} expected to close within 30 days."
        )
        recs.append("Review the deals closing this month and confirm next steps with each buyer.")
    for deal in snapshot["stale_deals"][:3]:
        risks.append(
            f"'{deal['name']}' has been in {deal['stage']} for {deal['days_in_stage']} days."
        )
    if snapshot["stale_deals"]:
        recs.append("Re-engage stale deals or move them to lost to keep the forecast honest.")
    outbox = snapshot["outbox"]
    if outbox["awaiting_approval"]:
        recs.append(
            f"Approve or discard {outbox['awaiting_approval']} agent-drafted message(s) waiting in the outbox."
        )
    funnel = {f["status"]: f["count"] for f in snapshot["lead_funnel"]}
    if funnel.get("new", 0) > 5:
        recs.append(
            f"Run the lead pipeline on {funnel['new']} new lead(s) that haven't been qualified."
        )
    failing = [
        a for a in snapshot["agent_performance"] if a["failed"] and (a["success_rate"] or 0) < 0.8
    ]
    for agent in failing:
        risks.append(
            f"Agent '{agent['agent_type']}' failed {agent['failed']} of {agent['total']} task(s)."
        )
    if not open_deals:
        risks.append("The pipeline is empty.")
        recs.append("Import or capture leads and run the lead pipeline to build pipeline.")
    return RevenueInsights(
        headline=headline,
        highlights=highlights or ["No closed revenue yet in the last 90 days."],
        risks=risks or ["No material risks detected."],
        recommendations=recs or ["Keep qualifying inbound leads promptly."],
    )


INSIGHTS_SYSTEM = (
    "You are a revenue operations analyst. From the metrics JSON, write a headline, up to "
    "4 highlights, up to 4 risks, and up to 4 specific recommendations. Use only numbers "
    "present in the data and state the currency. No generic advice."
)


@register_agent
class RevenueInsightsAgent(Agent[NoInput]):
    name = "revenue_insights"
    title = "Revenue Insights"
    description = (
        "Analyses pipeline, forecast, funnel and agent metrics into risks and recommendations."
    )
    input_model = NoInput
    tools = ("revenue_snapshot",)

    async def run(self, ctx: AgentContext, payload: NoInput) -> AgentResult:
        snapshot = await ctx.tools.call("revenue_snapshot")
        insights, engine = await structured_or_heuristic(
            ctx,
            system=INSIGHTS_SYSTEM,
            prompt=f"Metrics:\n{as_json(snapshot)}",
            schema=RevenueInsights,
            heuristic=lambda: heuristic_insights(snapshot),
        )
        return AgentResult.done(
            insights=insights.model_dump(), engine=engine, generated_at=snapshot["generated_at"]
        )
