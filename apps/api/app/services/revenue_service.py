"""Revenue Intelligence: pipeline, forecast, funnel, channel and agent analytics."""

from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import DealStage, Direction, LeadStatus, MessageStatus, TaskStatus
from app.models.agent_task import AgentTask
from app.models.crm import Interaction
from app.models.integration import OutboundMessage
from app.repositories.crm_repository import DealRepository, LeadRepository

FUNNEL_ORDER = [
    LeadStatus.NEW,
    LeadStatus.ENRICHED,
    LeadStatus.QUALIFIED,
    LeadStatus.CONTACTED,
    LeadStatus.MEETING_SCHEDULED,
    LeadStatus.CONVERTED,
]
SALES_READY = {
    LeadStatus.QUALIFIED,
    LeadStatus.CONTACTED,
    LeadStatus.MEETING_SCHEDULED,
    LeadStatus.CONVERTED,
}
STALE_AFTER_DAYS = 21


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def _money(value: Decimal) -> float:
    return float(round(value, 2))


class RevenueService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def summary(self, organization_id: UUID, now: datetime | None = None) -> dict[str, Any]:
        now = now or datetime.now(UTC)
        window_start = now - timedelta(days=90)
        deals = await DealRepository(self.session).all_active(organization_id)

        currency = Counter(d.currency for d in deals).most_common(1)[0][0] if deals else "USD"
        stages: dict[DealStage, dict[str, Any]] = {
            s: {
                "stage": s.value,
                "count": 0,
                "amount": Decimal("0"),
                "weighted_amount": Decimal("0"),
            }
            for s in DealStage
        }
        open_amount = weighted = Decimal("0")
        won_amount = lost_amount = Decimal("0")
        won_count = lost_count = 0
        cycle_days: list[float] = []
        closing_count = 0
        closing_amount = Decimal("0")
        stale: list[dict[str, Any]] = []

        for deal in deals:
            stage = DealStage(deal.stage)
            bucket = stages[stage]
            bucket["count"] += 1
            bucket["amount"] += deal.amount
            weight = deal.amount * Decimal(deal.probability) / Decimal(100)
            bucket["weighted_amount"] += weight
            closed_at = _aware(deal.closed_at)
            if not stage.is_closed:
                open_amount += deal.amount
                weighted += weight
                if (
                    deal.expected_close_date
                    and deal.expected_close_date <= (now + timedelta(days=30)).date()
                ):
                    closing_count += 1
                    closing_amount += deal.amount
                changed = _aware(deal.stage_changed_at) or _aware(deal.created_at) or now
                days_in_stage = (now - changed).days
                if days_in_stage >= STALE_AFTER_DAYS:
                    stale.append(
                        {
                            "id": str(deal.id),
                            "name": deal.name,
                            "stage": stage.value,
                            "amount": _money(deal.amount),
                            "days_in_stage": days_in_stage,
                        }
                    )
            elif closed_at is None or closed_at >= window_start:
                if stage == DealStage.WON:
                    won_count += 1
                    won_amount += deal.amount
                    created = _aware(deal.created_at)
                    if closed_at and created:
                        cycle_days.append((closed_at - created).total_seconds() / 86400)
                else:
                    lost_count += 1
                    lost_amount += deal.amount

        closed = won_count + lost_count
        lead_counts = await LeadRepository(self.session).status_counts(organization_id)
        total_leads = sum(lead_counts.values())
        sales_ready = sum(lead_counts.get(s.value, 0) for s in SALES_READY)

        return {
            "generated_at": now.isoformat(),
            "currency": currency,
            "pipeline": [
                {
                    **v,
                    "amount": _money(v["amount"]),
                    "weighted_amount": _money(v["weighted_amount"]),
                }
                for v in stages.values()
            ],
            "open_pipeline_amount": _money(open_amount),
            "weighted_forecast": _money(weighted),
            "won_amount_90d": _money(won_amount),
            "lost_amount_90d": _money(lost_amount),
            "won_count_90d": won_count,
            "lost_count_90d": lost_count,
            "win_rate": round(won_count / closed, 4) if closed else None,
            "avg_won_deal_size": _money(won_amount / won_count) if won_count else None,
            "avg_sales_cycle_days": round(sum(cycle_days) / len(cycle_days), 1)
            if cycle_days
            else None,
            "closing_next_30d": {
                "count": closing_count,
                "amount": _money(closing_amount),
            },
            "stale_deals": sorted(stale, key=lambda d: d["days_in_stage"], reverse=True)[:5],
            "lead_funnel": [
                {"status": s.value, "count": lead_counts.get(s.value, 0)} for s in FUNNEL_ORDER
            ]
            + [
                {"status": s.value, "count": lead_counts.get(s.value, 0)}
                for s in (LeadStatus.UNQUALIFIED, LeadStatus.LOST)
            ],
            "total_leads": total_leads,
            "sales_ready_rate": round(sales_ready / total_leads, 4) if total_leads else None,
            "conversion_rate": round(
                lead_counts.get(LeadStatus.CONVERTED.value, 0) / total_leads, 4
            )
            if total_leads
            else None,
            "channel_activity_30d": await self._channel_activity(
                organization_id, now - timedelta(days=30)
            ),
            "agent_performance": await self._agent_performance(organization_id),
            "outbox": await self._outbox(organization_id, now - timedelta(days=30)),
        }

    async def _channel_activity(
        self, organization_id: UUID, since: datetime
    ) -> list[dict[str, Any]]:
        rows = await self.session.execute(
            select(Interaction.channel, Interaction.direction, func.count())
            .where(Interaction.organization_id == organization_id, Interaction.occurred_at >= since)
            .group_by(Interaction.channel, Interaction.direction)
        )
        grouped: dict[str, dict[str, int]] = defaultdict(
            lambda: {"inbound": 0, "outbound": 0, "internal": 0}
        )
        for channel, direction, count in rows.all():
            grouped[channel.value][Direction(direction).value] += int(count)
        return sorted(
            ({"channel": c, **v, "total": sum(v.values())} for c, v in grouped.items()),
            key=lambda r: r["total"],
            reverse=True,
        )

    async def _agent_performance(self, organization_id: UUID) -> list[dict[str, Any]]:
        rows = await self.session.execute(
            select(
                AgentTask.agent_type, AgentTask.status, AgentTask.started_at, AgentTask.finished_at
            ).where(AgentTask.organization_id == organization_id)
        )
        stats: dict[str, dict[str, Any]] = defaultdict(
            lambda: {"total": 0, "succeeded": 0, "failed": 0, "active": 0, "durations": []}
        )
        for agent_type, status, started, finished in rows.all():
            entry = stats[agent_type]
            entry["total"] += 1
            if status == TaskStatus.SUCCEEDED:
                entry["succeeded"] += 1
                if started and finished:
                    entry["durations"].append((_aware(finished) - _aware(started)).total_seconds())  # type: ignore[operator]
            elif status == TaskStatus.FAILED:
                entry["failed"] += 1
            elif status in (TaskStatus.PENDING, TaskStatus.RUNNING, TaskStatus.WAITING):
                entry["active"] += 1
        result = []
        for agent_type, entry in sorted(stats.items()):
            finished_count = entry["succeeded"] + entry["failed"]
            durations = entry.pop("durations")
            result.append(
                {
                    "agent_type": agent_type,
                    **entry,
                    "success_rate": round(entry["succeeded"] / finished_count, 4)
                    if finished_count
                    else None,
                    "avg_duration_seconds": round(sum(durations) / len(durations), 3)
                    if durations
                    else None,
                }
            )
        return result

    async def _outbox(self, organization_id: UUID, since: datetime) -> dict[str, int]:
        rows = await self.session.execute(
            select(OutboundMessage.status, func.count())
            .where(OutboundMessage.organization_id == organization_id)
            .group_by(OutboundMessage.status)
        )
        counts = {MessageStatus(s).value: int(c) for s, c in rows.all()}
        sent_recent = (
            await self.session.execute(
                select(func.count())
                .select_from(OutboundMessage)
                .where(
                    OutboundMessage.organization_id == organization_id,
                    OutboundMessage.status == MessageStatus.SENT,
                    OutboundMessage.sent_at >= since,
                )
            )
        ).scalar_one()
        return {
            "awaiting_approval": counts.get("draft", 0),
            "approved_pending_delivery": counts.get("approved", 0),
            "sent_30d": int(sent_recent),
            "failed": counts.get("failed", 0),
        }


def today() -> date:
    return datetime.now(UTC).date()
