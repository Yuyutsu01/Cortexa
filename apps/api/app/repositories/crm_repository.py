"""CRM Repositories: leads, interactions and deals (all tenant-scoped)."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import DealStage, LeadStatus
from app.models.crm import Interaction, Lead
from app.models.deal import Deal
from app.repositories.base import TenantRepository
from app.schemas.common import PaginationParams, SortParams

LEAD_SORTABLE = {"created_at", "updated_at", "score", "full_name", "company", "status"}
DEAL_SORTABLE = {"created_at", "updated_at", "amount", "expected_close_date", "name", "stage"}


def _safe_sort(sort: SortParams | None, allowed: set[str]) -> SortParams | None:
    if sort is None or sort.sort_by in allowed:
        return sort
    return SortParams(sort_by="created_at", order=sort.order)


class LeadRepository(TenantRepository[Lead]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(Lead, session)

    async def search(
        self,
        organization_id: UUID,
        pagination: PaginationParams,
        sort: SortParams | None = None,
        status: LeadStatus | None = None,
        query: str | None = None,
        min_score: int | None = None,
    ) -> tuple[Sequence[Lead], int]:
        stmt = select(Lead).where(Lead.organization_id == organization_id, Lead.is_deleted == False)  # noqa: E712
        if status is not None:
            stmt = stmt.where(Lead.status == status)
        if min_score is not None:
            stmt = stmt.where(Lead.score >= min_score)
        if query:
            like = f"%{query.strip().lower()}%"
            stmt = stmt.where(
                or_(
                    func.lower(Lead.full_name).like(like),
                    func.lower(func.coalesce(Lead.email, "")).like(like),
                    func.lower(func.coalesce(Lead.company, "")).like(like),
                )
            )
        total = (
            await self.session.execute(select(func.count()).select_from(stmt.subquery()))
        ).scalar_one()
        stmt = self._apply_sorting(stmt, _safe_sort(sort, LEAD_SORTABLE))
        stmt = stmt.offset(pagination.offset).limit(pagination.limit)
        return (await self.session.execute(stmt)).scalars().all(), total

    async def get_by_email(self, organization_id: UUID, email: str) -> Lead | None:
        result = await self.session.execute(
            select(Lead).where(
                Lead.organization_id == organization_id,
                func.lower(Lead.email) == email.strip().lower(),
                Lead.is_deleted == False,  # noqa: E712
            )
        )
        lead: Lead | None = result.scalars().first()
        return lead

    async def status_counts(self, organization_id: UUID) -> dict[str, int]:
        result = await self.session.execute(
            select(Lead.status, func.count())
            .where(Lead.organization_id == organization_id, Lead.is_deleted == False)  # noqa: E712
            .group_by(Lead.status)
        )
        return {LeadStatus(s).value: int(c) for s, c in result.all()}


class InteractionRepository(TenantRepository[Interaction]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(Interaction, session)

    async def for_lead(
        self, organization_id: UUID, lead_id: UUID, limit: int = 50, newest_first: bool = True
    ) -> Sequence[Interaction]:
        order = Interaction.occurred_at.desc() if newest_first else Interaction.occurred_at.asc()
        result = await self.session.execute(
            select(Interaction)
            .where(Interaction.organization_id == organization_id, Interaction.lead_id == lead_id)
            .order_by(order, Interaction.created_at.desc())
            .limit(limit)
        )
        return result.scalars().all()

    async def find_external(self, organization_id: UUID, external_id: str) -> Interaction | None:
        result = await self.session.execute(
            select(Interaction).where(
                Interaction.organization_id == organization_id,
                Interaction.external_id == external_id,
            )
        )
        interaction: Interaction | None = result.scalars().first()
        return interaction


class DealRepository(TenantRepository[Deal]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(Deal, session)

    async def search(
        self,
        organization_id: UUID,
        pagination: PaginationParams,
        sort: SortParams | None = None,
        stage: DealStage | None = None,
        lead_id: UUID | None = None,
    ) -> tuple[Sequence[Deal], int]:
        stmt = select(Deal).where(Deal.organization_id == organization_id, Deal.is_deleted == False)  # noqa: E712
        if stage is not None:
            stmt = stmt.where(Deal.stage == stage)
        if lead_id is not None:
            stmt = stmt.where(Deal.lead_id == lead_id)
        total = (
            await self.session.execute(select(func.count()).select_from(stmt.subquery()))
        ).scalar_one()
        stmt = self._apply_sorting(stmt, _safe_sort(sort, DEAL_SORTABLE))
        stmt = stmt.offset(pagination.offset).limit(pagination.limit)
        return (await self.session.execute(stmt)).scalars().all(), total

    async def all_active(self, organization_id: UUID) -> Sequence[Deal]:
        result = await self.session.execute(
            select(Deal).where(Deal.organization_id == organization_id, Deal.is_deleted == False)  # noqa: E712
        )
        return result.scalars().all()

    async def open_for_lead(self, organization_id: UUID, lead_id: UUID) -> Deal | None:
        result = await self.session.execute(
            select(Deal).where(
                Deal.organization_id == organization_id,
                Deal.lead_id == lead_id,
                Deal.is_deleted == False,  # noqa: E712
                Deal.stage.not_in([DealStage.WON, DealStage.LOST]),
            )
        )
        deal: Deal | None = result.scalars().first()
        return deal
