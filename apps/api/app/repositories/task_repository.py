"""Agent Task Repository."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import TaskStatus
from app.models.agent_task import AgentTask, TaskEvent
from app.models.crm import ToolInvocation
from app.repositories.base import TenantRepository
from app.schemas.common import PaginationParams, SortParams


class TaskRepository(TenantRepository[AgentTask]):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(AgentTask, session)

    async def list_filtered(
        self,
        organization_id: UUID,
        pagination: PaginationParams,
        sort: SortParams | None = None,
        status: TaskStatus | None = None,
        agent_type: str | None = None,
        subject_type: str | None = None,
        subject_id: str | None = None,
        root_only: bool = False,
    ) -> tuple[Sequence[AgentTask], int]:
        query = select(AgentTask).where(AgentTask.organization_id == organization_id)
        if status is not None:
            query = query.where(AgentTask.status == status)
        if agent_type:
            query = query.where(AgentTask.agent_type == agent_type)
        if subject_type:
            query = query.where(AgentTask.subject_type == subject_type)
        if subject_id:
            query = query.where(AgentTask.subject_id == subject_id)
        if root_only:
            query = query.where(AgentTask.parent_id.is_(None))

        total = (
            await self.session.execute(select(func.count()).select_from(query.subquery()))
        ).scalar_one()
        query = self._apply_sorting(query, sort).offset(pagination.offset).limit(pagination.limit)
        return (await self.session.execute(query)).scalars().all(), total

    async def events(self, organization_id: UUID, task_id: UUID) -> Sequence[TaskEvent]:
        result = await self.session.execute(
            select(TaskEvent)
            .where(TaskEvent.task_id == task_id, TaskEvent.organization_id == organization_id)
            .order_by(TaskEvent.created_at, TaskEvent.id)
        )
        return result.scalars().all()

    async def children(self, organization_id: UUID, task_id: UUID) -> Sequence[AgentTask]:
        result = await self.session.execute(
            select(AgentTask)
            .where(AgentTask.parent_id == task_id, AgentTask.organization_id == organization_id)
            .order_by(AgentTask.created_at)
        )
        return result.scalars().all()

    async def tool_calls(self, organization_id: UUID, task_id: UUID) -> Sequence[ToolInvocation]:
        result = await self.session.execute(
            select(ToolInvocation)
            .where(
                ToolInvocation.task_id == task_id,
                ToolInvocation.organization_id == organization_id,
            )
            .order_by(ToolInvocation.created_at)
        )
        return result.scalars().all()

    async def status_counts(self, organization_id: UUID) -> dict[str, int]:
        result = await self.session.execute(
            select(AgentTask.status, func.count())
            .where(AgentTask.organization_id == organization_id)
            .group_by(AgentTask.status)
        )
        return {TaskStatus(status).value: int(count) for status, count in result.all()}
