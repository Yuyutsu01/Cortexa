"""CRM Tools: read and update leads, interactions and deals, and find meeting slots."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field

from app.domain.enums import Channel, DealStage, Direction, LeadStatus
from app.integrations.outbox import queue_crm_sync
from app.models.crm import Interaction, Lead
from app.models.deal import Deal
from app.repositories.crm_repository import DealRepository, InteractionRepository, LeadRepository
from app.tools.base import Tool, ToolContext, ToolError, register_tool


def lead_to_dict(lead: Lead) -> dict[str, Any]:
    return {
        "id": str(lead.id),
        "full_name": lead.full_name,
        "email": lead.email,
        "company": lead.company,
        "title": lead.title,
        "phone": lead.phone,
        "website": lead.website,
        "source": lead.source,
        "status": LeadStatus(lead.status).value,
        "score": lead.score,
        "score_reason": lead.score_reason,
        "attributes": lead.attributes or {},
        "last_contacted_at": lead.last_contacted_at.isoformat() if lead.last_contacted_at else None,
    }


def interaction_to_dict(item: Interaction) -> dict[str, Any]:
    return {
        "id": str(item.id),
        "channel": Channel(item.channel).value,
        "direction": Direction(item.direction).value,
        "subject": item.subject,
        "body": item.body,
        "occurred_at": item.occurred_at.isoformat() if item.occurred_at else None,
    }


def deal_to_dict(deal: Deal) -> dict[str, Any]:
    return {
        "id": str(deal.id),
        "name": deal.name,
        "lead_id": str(deal.lead_id) if deal.lead_id else None,
        "amount": str(deal.amount),
        "currency": deal.currency,
        "stage": DealStage(deal.stage).value,
        "probability": deal.probability,
    }


async def load_lead(ctx: ToolContext, lead_id: UUID) -> Lead:
    lead = await LeadRepository(ctx.session).get_by_id(ctx.organization_id, lead_id)
    if lead is None:
        raise ToolError(f"Lead '{lead_id}' not found", "LEAD_NOT_FOUND")
    return lead


class LeadRef(BaseModel):
    lead_id: UUID = Field(..., description="Lead identifier")


@register_tool
class GetLeadTool(Tool[LeadRef]):
    name = "get_lead"
    description = "Fetch a lead's profile, status, score and agent-derived attributes."
    args_model = LeadRef

    async def invoke(self, ctx: ToolContext, args: LeadRef) -> dict[str, Any]:
        return lead_to_dict(await load_lead(ctx, args.lead_id))


class UpdateLeadArgs(BaseModel):
    lead_id: UUID
    status: LeadStatus | None = None
    score: int | None = Field(default=None, ge=0, le=100)
    score_reason: str | None = Field(default=None, max_length=4000)
    company: str | None = Field(default=None, max_length=150)
    title: str | None = Field(default=None, max_length=150)
    attributes: dict[str, Any] | None = Field(
        default=None, description="Top-level keys are merged into the lead's attributes"
    )


@register_tool
class UpdateLeadTool(Tool[UpdateLeadArgs]):
    name = "update_lead"
    description = "Update a lead's status, score or attributes (attribute keys are merged)."
    args_model = UpdateLeadArgs
    mutates = True

    async def invoke(self, ctx: ToolContext, args: UpdateLeadArgs) -> dict[str, Any]:
        lead = await load_lead(ctx, args.lead_id)
        old_status = LeadStatus(lead.status)
        if args.status is not None:
            lead.status = args.status
        if args.score is not None:
            lead.score = args.score
        if args.score_reason is not None:
            lead.score_reason = args.score_reason
        if args.company and not lead.company:
            lead.company = args.company
        if args.title and not lead.title:
            lead.title = args.title
        if args.attributes:
            lead.attributes = {**(lead.attributes or {}), **args.attributes}
        await ctx.session.flush()
        if args.status is not None and args.status != old_status:
            await queue_crm_sync(
                ctx.session,
                ctx.organization_id,
                "lead.status_changed",
                {"lead": lead_to_dict(lead), "previous_status": old_status.value},
                subject_type="lead",
                subject_id=str(lead.id),
            )
        return lead_to_dict(lead)


class ListInteractionsArgs(BaseModel):
    lead_id: UUID
    limit: int = Field(default=10, ge=1, le=50)


@register_tool
class ListInteractionsTool(Tool[ListInteractionsArgs]):
    name = "list_interactions"
    description = "List a lead's most recent interactions, newest first."
    args_model = ListInteractionsArgs

    async def invoke(self, ctx: ToolContext, args: ListInteractionsArgs) -> dict[str, Any]:
        await load_lead(ctx, args.lead_id)
        items = await InteractionRepository(ctx.session).for_lead(
            ctx.organization_id, args.lead_id, limit=args.limit
        )
        return {"interactions": [interaction_to_dict(i) for i in items]}


class LogInteractionArgs(BaseModel):
    lead_id: UUID
    channel: Channel = Channel.NOTE
    direction: Direction = Direction.INTERNAL
    subject: str | None = Field(default=None, max_length=255)
    body: str = Field(..., min_length=1, max_length=20000)


@register_tool
class LogInteractionTool(Tool[LogInteractionArgs]):
    name = "log_interaction"
    description = "Record a note or touchpoint on a lead's timeline."
    args_model = LogInteractionArgs
    mutates = True

    async def invoke(self, ctx: ToolContext, args: LogInteractionArgs) -> dict[str, Any]:
        await load_lead(ctx, args.lead_id)
        item = Interaction(
            lead_id=args.lead_id,
            channel=args.channel,
            direction=args.direction,
            subject=args.subject,
            body=args.body,
            occurred_at=datetime.now(UTC),
            meta={"source": "agent", "task_id": str(ctx.task_id) if ctx.task_id else None},
        )
        await InteractionRepository(ctx.session).create(ctx.organization_id, item)
        return interaction_to_dict(item)


class UpsertDealArgs(BaseModel):
    lead_id: UUID
    stage: DealStage = DealStage.QUALIFICATION
    amount: Decimal = Field(default=Decimal("0"), ge=0)
    name: str | None = Field(default=None, max_length=200)


@register_tool
class UpsertDealForLeadTool(Tool[UpsertDealArgs]):
    name = "upsert_deal_for_lead"
    description = "Open a deal for a lead, or advance its open deal to the given stage if that moves it forward."
    args_model = UpsertDealArgs
    mutates = True

    async def invoke(self, ctx: ToolContext, args: UpsertDealArgs) -> dict[str, Any]:
        lead = await load_lead(ctx, args.lead_id)
        repo = DealRepository(ctx.session)
        deal = await repo.open_for_lead(ctx.organization_id, lead.id)
        order = list(DealStage)
        now = datetime.now(UTC)
        created = deal is None
        if deal is None:
            deal = Deal(
                name=args.name or f"{lead.company or lead.full_name} opportunity",
                lead_id=lead.id,
                amount=args.amount,
                stage=args.stage,
                probability=args.stage.default_probability,
                stage_changed_at=now,
                expected_close_date=(now + timedelta(days=45)).date(),
            )
            await repo.create(ctx.organization_id, deal)
        elif (
            order.index(args.stage) > order.index(DealStage(deal.stage))
            and not args.stage.is_closed
        ):
            deal.stage = args.stage
            deal.probability = args.stage.default_probability
            deal.stage_changed_at = now
            if args.amount and not deal.amount:
                deal.amount = args.amount
            await ctx.session.flush()
        return {"created": created, "deal": deal_to_dict(deal)}


class MeetingSlotArgs(BaseModel):
    days_ahead: int = Field(default=5, ge=1, le=21, description="Business days to search")
    count: int = Field(default=3, ge=1, le=10)
    duration_minutes: int = Field(default=30, ge=15, le=240)
    timezone: str = Field(default="UTC", description="IANA timezone, e.g. Europe/Berlin")
    start_hour: int = Field(default=10, ge=0, le=23)
    end_hour: int = Field(default=16, ge=1, le=24)


@register_tool
class FindMeetingSlotsTool(Tool[MeetingSlotArgs]):
    name = "find_meeting_slots"
    description = "Propose meeting slots on upcoming business days within working hours."
    args_model = MeetingSlotArgs

    async def invoke(self, ctx: ToolContext, args: MeetingSlotArgs) -> dict[str, Any]:
        try:
            tz = ZoneInfo(args.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            raise ToolError(f"Unknown timezone '{args.timezone}'", "BAD_TIMEZONE") from None
        if args.end_hour <= args.start_hour:
            raise ToolError("end_hour must be after start_hour", "BAD_HOURS")

        now = datetime.now(tz)
        slots: list[dict[str, str]] = []
        day = now.date()
        business_days = 0
        # Spread proposals across days, rotating through morning/midday/afternoon.
        hours = [args.start_hour, (args.start_hour + args.end_hour) // 2, args.end_hour - 1]
        while len(slots) < args.count and business_days < args.days_ahead:
            day = day + timedelta(days=1)
            if day.weekday() >= 5:
                continue
            business_days += 1
            hour = hours[len(slots) % len(hours)]
            start = datetime(day.year, day.month, day.day, hour, 0, tzinfo=tz)
            end = start + timedelta(minutes=args.duration_minutes)
            slots.append(
                {
                    "start": start.isoformat(),
                    "end": end.isoformat(),
                    "label": start.strftime("%A %d %B, %H:%M") + f" ({args.timezone})",
                }
            )
        return {"timezone": args.timezone, "slots": slots}
