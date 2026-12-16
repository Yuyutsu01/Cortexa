"""Agent Task Service: queue, inspect, cancel and retry agent work."""

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import CortexaException, ResourceNotFoundError
from app.domain.enums import AuditAction, TaskStatus
from app.models.agent_task import AgentTask
from app.repositories.task_repository import TaskRepository
from app.runtime.runner import TaskRuntime
from app.schemas.common import PaginationParams, SortParams
from app.schemas.task import TaskCreate, TaskDetail, TaskEventRead, TaskRead, ToolInvocationRead
from app.services.audit_service import AuditService
from app.services.base import BaseService


class TaskInputError(CortexaException):
    def __init__(self, agent_type: str, exc: ValidationError) -> None:
        super().__init__(
            message=f"Invalid input for agent '{agent_type}'",
            code="VALIDATION_ERROR",
            status_code=422,
            details=exc.errors(include_url=False, include_context=False),
        )


class TaskService(BaseService):
    def __init__(self, session: AsyncSession, runtime: TaskRuntime | None = None) -> None:
        super().__init__(session)
        self.repo = TaskRepository(session)
        self.runtime = runtime or TaskRuntime()
        self.audit = AuditService(session)

    async def enqueue(
        self,
        organization_id: UUID,
        actor_id: UUID | None,
        agent_type: str,
        payload: dict[str, Any],
        *,
        priority: int = 0,
        subject_type: str | None = None,
        subject_id: str | None = None,
        audit: bool = True,
    ) -> AgentTask:
        """Queue a task inside the caller's unit of work (no commit of its own)."""
        try:
            task = await self.runtime.create_task(
                self.session,
                organization_id=organization_id,
                agent_type=agent_type,
                payload=payload,
                priority=priority,
                created_by_user_id=actor_id,
                subject_type=subject_type,
                subject_id=subject_id,
            )
        except ValidationError as exc:
            raise TaskInputError(agent_type, exc) from exc
        if audit:
            await self.audit.log_event(
                action=AuditAction.TASK_CREATED,
                resource_type="agent_task",
                resource_id=str(task.id),
                organization_id=organization_id,
                user_id=actor_id,
                changes={"agent_type": agent_type},
            )
        return task

    async def create(self, organization_id: UUID, actor_id: UUID, request: TaskCreate) -> AgentTask:
        agent_cls = self.runtime.registry.get(request.agent_type)
        subject_type = agent_cls.subject_type if agent_cls else None
        subject_id = None
        if subject_type:
            subject_id = str(request.input.get(f"{subject_type}_id") or "") or None
        async with self.transaction():
            task = await self.enqueue(
                organization_id,
                actor_id,
                request.agent_type,
                request.input,
                priority=request.priority,
                subject_type=subject_type if subject_id else None,
                subject_id=subject_id,
            )
        return task

    async def get(self, organization_id: UUID, task_id: UUID) -> AgentTask:
        task = await self.repo.get_by_id(organization_id, task_id)
        if task is None:
            raise ResourceNotFoundError("Task", task_id)
        return task

    async def detail(self, organization_id: UUID, task_id: UUID) -> TaskDetail:
        task = await self.get(organization_id, task_id)
        events = await self.repo.events(organization_id, task_id)
        children = await self.repo.children(organization_id, task_id)
        calls = await self.repo.tool_calls(organization_id, task_id)
        return TaskDetail(
            **TaskRead.model_validate(task).model_dump(),
            events=[TaskEventRead.model_validate(e) for e in events],
            children=[TaskRead.model_validate(c) for c in children],
            tool_calls=[ToolInvocationRead.model_validate(c) for c in calls],
        )

    async def list(
        self,
        organization_id: UUID,
        pagination: PaginationParams,
        sort: SortParams | None = None,
        **filters: Any,
    ) -> tuple[Sequence[AgentTask], int]:
        return await self.repo.list_filtered(organization_id, pagination, sort, **filters)

    async def cancel(self, organization_id: UUID, task_id: UUID, actor_id: UUID) -> AgentTask:
        async with self.transaction():
            task = await self.get(organization_id, task_id)
            await self.runtime.cancel(self.session, task, "Cancelled by user")
            await self.audit.log_event(
                action=AuditAction.TASK_CANCELLED,
                resource_type="agent_task",
                resource_id=str(task.id),
                organization_id=organization_id,
                user_id=actor_id,
            )
        return task

    async def retry(self, organization_id: UUID, task_id: UUID, actor_id: UUID) -> AgentTask:
        async with self.transaction():
            task = await self.get(organization_id, task_id)
            await self.runtime.retry(self.session, task)
            await self.audit.log_event(
                action=AuditAction.TASK_RETRIED,
                resource_type="agent_task",
                resource_id=str(task.id),
                organization_id=organization_id,
                user_id=actor_id,
            )
        return task

    async def stats(self, organization_id: UUID) -> dict[str, int]:
        counts = await self.repo.status_counts(organization_id)
        return {s.value: counts.get(s.value, 0) for s in TaskStatus}
