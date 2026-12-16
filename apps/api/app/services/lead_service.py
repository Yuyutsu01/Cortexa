"""Lead & Deal Services."""

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import DomainRuleError, ResourceNotFoundError
from app.domain.enums import AuditAction, Channel, DealStage, Direction, LeadStatus
from app.integrations.outbox import queue_crm_sync
from app.models.agent_task import AgentTask
from app.models.crm import Interaction, Lead
from app.models.deal import Deal
from app.repositories.crm_repository import DealRepository, InteractionRepository, LeadRepository
from app.schemas.common import PaginationParams, SortParams
from app.schemas.crm import DealCreate, DealUpdate, InteractionCreate, LeadCreate, LeadUpdate
from app.services.audit_service import AuditService
from app.services.base import BaseService
from app.services.task_service import TaskService
from app.tools.crm import deal_to_dict, lead_to_dict


class DuplicateLeadError(DomainRuleError):
    def __init__(self, email: str) -> None:
        super().__init__(f"A lead with email '{email}' already exists", code="LEAD_EXISTS")


class LeadService(BaseService):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session)
        self.leads = LeadRepository(session)
        self.interactions = InteractionRepository(session)
        self.tasks = TaskService(session)
        self.audit = AuditService(session)

    async def get(self, organization_id: UUID, lead_id: UUID) -> Lead:
        lead = await self.leads.get_by_id(organization_id, lead_id)
        if lead is None:
            raise ResourceNotFoundError("Lead", lead_id)
        return lead

    async def create(
        self, organization_id: UUID, actor_id: UUID | None, request: LeadCreate
    ) -> tuple[Lead, AgentTask | None]:
        async with self.transaction():
            if request.email and await self.leads.get_by_email(organization_id, request.email):
                raise DuplicateLeadError(request.email)
            lead = Lead(
                **request.model_dump(exclude={"notes", "run_pipeline"}),
                status=LeadStatus.NEW,
                attributes={},
                owner_user_id=actor_id,
            )
            if lead.email:
                lead.email = lead.email.lower()
            await self.leads.create(organization_id, lead)
            if request.notes:
                await self.interactions.create(
                    organization_id,
                    Interaction(
                        lead_id=lead.id,
                        channel=Channel.NOTE,
                        direction=Direction.INTERNAL,
                        body=request.notes,
                        occurred_at=datetime.now(UTC),
                        author_user_id=actor_id,
                        meta={},
                    ),
                )
            task = None
            if request.run_pipeline:
                task = await self.start_pipeline(organization_id, actor_id, lead.id)
            await self.audit.log_event(
                action=AuditAction.LEAD_CREATED,
                resource_type="lead",
                resource_id=str(lead.id),
                organization_id=organization_id,
                user_id=actor_id,
                changes={"full_name": lead.full_name, "email": lead.email},
            )
        return lead, task

    async def list(
        self,
        organization_id: UUID,
        pagination: PaginationParams,
        sort: SortParams | None = None,
        **filters: Any,
    ) -> tuple[Sequence[Lead], int]:
        return await self.leads.search(organization_id, pagination, sort, **filters)

    async def update(
        self, organization_id: UUID, lead_id: UUID, actor_id: UUID, request: LeadUpdate
    ) -> Lead:
        changes = request.model_dump(exclude_unset=True)
        async with self.transaction():
            lead = await self.get(organization_id, lead_id)
            old_status = LeadStatus(lead.status)
            if changes.get("email") and changes["email"].lower() != (lead.email or ""):
                existing = await self.leads.get_by_email(organization_id, changes["email"])
                if existing and existing.id != lead.id:
                    raise DuplicateLeadError(changes["email"])
                changes["email"] = changes["email"].lower()
            for key, value in changes.items():
                setattr(lead, key, value)
            await self.leads.update(organization_id, lead)
            if "status" in changes and LeadStatus(lead.status) != old_status:
                await queue_crm_sync(
                    self.session,
                    organization_id,
                    "lead.status_changed",
                    {"lead": lead_to_dict(lead), "previous_status": old_status.value},
                    subject_type="lead",
                    subject_id=str(lead.id),
                )
            await self.audit.log_event(
                action=AuditAction.LEAD_UPDATED,
                resource_type="lead",
                resource_id=str(lead.id),
                organization_id=organization_id,
                user_id=actor_id,
                changes={k: str(v) for k, v in changes.items()},
            )
        return lead

    async def delete(self, organization_id: UUID, lead_id: UUID, actor_id: UUID) -> None:
        async with self.transaction():
            lead = await self.get(organization_id, lead_id)
            await self.leads.soft_delete(organization_id, lead)
            await self.audit.log_event(
                action=AuditAction.LEAD_DELETED,
                resource_type="lead",
                resource_id=str(lead.id),
                organization_id=organization_id,
                user_id=actor_id,
            )

    async def add_interaction(
        self,
        organization_id: UUID,
        lead_id: UUID,
        actor_id: UUID | None,
        request: InteractionCreate,
    ) -> tuple[Interaction, AgentTask | None]:
        async with self.transaction():
            lead = await self.get(organization_id, lead_id)
            item = Interaction(
                lead_id=lead.id,
                channel=request.channel,
                direction=request.direction,
                subject=request.subject,
                body=request.body,
                occurred_at=request.occurred_at or datetime.now(UTC),
                author_user_id=actor_id,
                meta={},
            )
            await self.interactions.create(organization_id, item)
            if request.direction == Direction.OUTBOUND:
                lead.last_contacted_at = item.occurred_at
            task = None
            if request.analyze and request.direction == Direction.INBOUND:
                task = await self.tasks.enqueue(
                    organization_id,
                    actor_id,
                    "conversation_analysis",
                    {"lead_id": str(lead.id), "interaction_id": str(item.id)},
                    subject_type="lead",
                    subject_id=str(lead.id),
                )
        return item, task

    async def list_interactions(
        self, organization_id: UUID, lead_id: UUID
    ) -> Sequence[Interaction]:
        await self.get(organization_id, lead_id)
        return await self.interactions.for_lead(organization_id, lead_id, limit=200)

    async def start_pipeline(
        self,
        organization_id: UUID,
        actor_id: UUID | None,
        lead_id: UUID,
        auto_follow_up: bool = True,
    ) -> AgentTask:
        """Queue the orchestrator for a lead (inside the caller's transaction if any)."""
        await self.get(organization_id, lead_id)
        return await self.tasks.enqueue(
            organization_id,
            actor_id,
            "lead_pipeline",
            {"lead_id": str(lead_id), "auto_follow_up": auto_follow_up},
            subject_type="lead",
            subject_id=str(lead_id),
        )

    async def run_pipeline(
        self, organization_id: UUID, actor_id: UUID, lead_id: UUID, auto_follow_up: bool
    ) -> AgentTask:
        async with self.transaction():
            return await self.start_pipeline(organization_id, actor_id, lead_id, auto_follow_up)


class DealService(BaseService):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session)
        self.deals = DealRepository(session)
        self.leads = LeadRepository(session)
        self.audit = AuditService(session)

    async def get(self, organization_id: UUID, deal_id: UUID) -> Deal:
        deal = await self.deals.get_by_id(organization_id, deal_id)
        if deal is None:
            raise ResourceNotFoundError("Deal", deal_id)
        return deal

    async def create(self, organization_id: UUID, actor_id: UUID, request: DealCreate) -> Deal:
        async with self.transaction():
            if (
                request.lead_id
                and await self.leads.get_by_id(organization_id, request.lead_id) is None
            ):
                raise ResourceNotFoundError("Lead", request.lead_id)
            now = datetime.now(UTC)
            deal = Deal(
                **request.model_dump(exclude={"probability"}),
                probability=request.probability
                if request.probability is not None
                else request.stage.default_probability,
                owner_user_id=actor_id,
                stage_changed_at=now,
                closed_at=now if request.stage.is_closed else None,
            )
            await self.deals.create(organization_id, deal)
            await self._sync(organization_id, deal, "deal.created")
            await self.audit.log_event(
                action=AuditAction.DEAL_CREATED,
                resource_type="deal",
                resource_id=str(deal.id),
                organization_id=organization_id,
                user_id=actor_id,
                changes={"name": deal.name, "amount": str(deal.amount), "stage": deal.stage.value},
            )
        return deal

    async def list(
        self,
        organization_id: UUID,
        pagination: PaginationParams,
        sort: SortParams | None = None,
        **filters: Any,
    ) -> tuple[Sequence[Deal], int]:
        return await self.deals.search(organization_id, pagination, sort, **filters)

    async def update(
        self, organization_id: UUID, deal_id: UUID, actor_id: UUID, request: DealUpdate
    ) -> Deal:
        changes = request.model_dump(exclude_unset=True)
        async with self.transaction():
            deal = await self.get(organization_id, deal_id)
            old_stage = DealStage(deal.stage)
            for key, value in changes.items():
                setattr(deal, key, value)
            new_stage = DealStage(deal.stage)
            if new_stage != old_stage:
                now = datetime.now(UTC)
                deal.stage_changed_at = now
                if "probability" not in changes:
                    deal.probability = new_stage.default_probability
                deal.closed_at = now if new_stage.is_closed else None
                if new_stage == DealStage.WON and deal.lead_id:
                    lead = await self.leads.get_by_id(organization_id, deal.lead_id)
                    if lead is not None:
                        lead.status = LeadStatus.CONVERTED
            await self.deals.update(organization_id, deal)
            if new_stage != old_stage:
                await self._sync(
                    organization_id, deal, "deal.stage_changed", previous_stage=old_stage.value
                )
            await self.audit.log_event(
                action=AuditAction.DEAL_UPDATED,
                resource_type="deal",
                resource_id=str(deal.id),
                organization_id=organization_id,
                user_id=actor_id,
                changes={k: str(v) for k, v in changes.items()},
            )
        return deal

    async def delete(self, organization_id: UUID, deal_id: UUID, actor_id: UUID) -> None:
        async with self.transaction():
            deal = await self.get(organization_id, deal_id)
            await self.deals.soft_delete(organization_id, deal)
            await self.audit.log_event(
                action=AuditAction.DEAL_DELETED,
                resource_type="deal",
                resource_id=str(deal.id),
                organization_id=organization_id,
                user_id=actor_id,
            )

    async def _sync(self, organization_id: UUID, deal: Deal, event: str, **extra: Any) -> None:
        await queue_crm_sync(
            self.session,
            organization_id,
            event,
            {"deal": deal_to_dict(deal), **extra},
            subject_type="deal",
            subject_id=str(deal.id),
        )
