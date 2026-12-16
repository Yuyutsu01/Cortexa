"""Agent Task Runtime.

:class:`TaskRuntime` owns lifecycle bookkeeping (transitions, events, children);
:class:`TaskRunner` claims and executes tasks. Execution semantics:

* **Claiming is atomic.** A guarded ``UPDATE … WHERE status = 'pending'`` means two
  runners can never execute the same task; on PostgreSQL candidates are also
  selected with ``FOR UPDATE SKIP LOCKED`` so workers don't contend.
* **Agent writes are transactional.** The agent's database changes commit together
  with the SUCCEEDED/WAITING transition; on any failure they are rolled back before
  the retry or failure is recorded.
* **Retries back off exponentially** up to ``max_attempts``; ``FatalAgentError`` and
  invalid input fail immediately.
* **Parents resume automatically** once all of their children are terminal.
* **Crashed workers don't strand tasks**: RUNNING tasks whose heartbeat is stale are
  re-queued by :meth:`TaskRunner.recover_stale`.
"""

import asyncio
import logging
import os
import socket
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.base import (
    AgentContext,
    AgentRegistry,
    AgentResult,
    FatalAgentError,
    RetryableAgentError,
    agent_registry,
)
from app.core.config import Settings, get_settings
from app.core.exceptions import DomainRuleError
from app.domain.enums import TaskStatus
from app.domain.task_state import ACTIVE_STATUSES, assert_transition, is_terminal
from app.llm.provider import LLMProvider, LLMRefusalError, LLMUnavailableError, get_llm_provider
from app.models.agent_task import AgentTask, TaskEvent
from app.tools.base import ToolContext, ToolError, ToolExecutor

logger = logging.getLogger(__name__)

WAKEUP_KEY = "cortexa:tasks:wakeup"


def utcnow() -> datetime:
    return datetime.now(UTC)


def _as_aware(value: datetime | None) -> datetime | None:
    # SQLite returns naive datetimes; treat them as UTC.
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


class UnknownAgentError(DomainRuleError):
    def __init__(self, agent_type: str) -> None:
        super().__init__(f"Unknown agent type '{agent_type}'", code="UNKNOWN_AGENT")


class TaskRuntime:
    """Lifecycle bookkeeping shared by the runner, services, and agents."""

    def __init__(self, registry: AgentRegistry = agent_registry, settings: Settings | None = None):
        self.registry = registry
        self.settings = settings or get_settings()

    async def transition(
        self,
        session: AsyncSession,
        task: AgentTask,
        target: TaskStatus,
        message: str = "",
        data: dict[str, Any] | None = None,
    ) -> None:
        current = TaskStatus(task.status)
        assert_transition(current, target)
        task.status = target
        session.add(
            TaskEvent(
                task_id=task.id,
                organization_id=task.organization_id,
                kind="transition",
                from_status=current.value,
                to_status=target.value,
                message=message,
                data=data,
            )
        )

    async def log(
        self,
        session: AsyncSession,
        task: AgentTask,
        message: str,
        data: dict[str, Any] | None = None,
    ) -> None:
        session.add(
            TaskEvent(
                task_id=task.id,
                organization_id=task.organization_id,
                kind="log",
                message=message[:4000],
                data=data,
            )
        )

    def validate_input(self, agent_type: str, payload: dict[str, Any]) -> dict[str, Any]:
        agent_cls = self.registry.get(agent_type)
        if agent_cls is None:
            raise UnknownAgentError(agent_type)
        return agent_cls.input_model.model_validate(payload).model_dump(mode="json")

    async def create_task(
        self,
        session: AsyncSession,
        *,
        organization_id: UUID,
        agent_type: str,
        payload: dict[str, Any],
        priority: int = 0,
        parent: AgentTask | None = None,
        created_by_user_id: UUID | None = None,
        subject_type: str | None = None,
        subject_id: str | None = None,
        max_attempts: int | None = None,
        run_after: datetime | None = None,
    ) -> AgentTask:
        clean = self.validate_input(agent_type, payload)
        task = AgentTask(
            organization_id=organization_id,
            agent_type=agent_type,
            status=TaskStatus.PENDING,
            priority=priority,
            input=clean,
            state={},
            attempts=0,
            max_attempts=max_attempts or self.settings.TASK_DEFAULT_MAX_ATTEMPTS,
            run_after=run_after,
            parent_id=parent.id if parent else None,
            created_by_user_id=created_by_user_id
            or (parent.created_by_user_id if parent else None),
            subject_type=subject_type,
            subject_id=subject_id,
        )
        session.add(task)
        await session.flush()
        await self.log(
            session,
            task,
            "Task queued" + (f" by parent {parent.agent_type}" if parent else ""),
            {"agent_type": agent_type},
        )
        return task

    async def spawn_child(
        self,
        session: AsyncSession,
        parent: AgentTask,
        agent_type: str,
        payload: dict[str, Any],
        *,
        subject_type: str | None,
        subject_id: str | None,
        priority: int,
    ) -> AgentTask:
        child = await self.create_task(
            session,
            organization_id=parent.organization_id,
            agent_type=agent_type,
            payload=payload,
            priority=priority,
            parent=parent,
            subject_type=subject_type,
            subject_id=subject_id,
        )
        await self.log(
            session, parent, f"Spawned child task '{agent_type}'", {"child_id": str(child.id)}
        )
        return child

    async def children(self, session: AsyncSession, task: AgentTask) -> list[AgentTask]:
        result = await session.execute(
            select(AgentTask)
            .where(
                AgentTask.parent_id == task.id, AgentTask.organization_id == task.organization_id
            )
            .order_by(AgentTask.created_at)
        )
        return list(result.scalars().all())

    async def has_active_children(self, session: AsyncSession, task: AgentTask) -> bool:
        # Sessions don't autoflush: push pending status changes before counting.
        await session.flush()
        result = await session.execute(
            select(func.count())
            .select_from(AgentTask)
            .where(AgentTask.parent_id == task.id, AgentTask.status.in_(list(ACTIVE_STATUSES)))
        )
        return bool(result.scalar_one())

    async def resume_parent_if_ready(self, session: AsyncSession, task: AgentTask) -> bool:
        """Re-queue a WAITING parent once its last active child has finished."""
        if task.parent_id is None:
            return False
        parent = await session.get(AgentTask, task.parent_id, with_for_update=True)
        if parent is None or parent.status != TaskStatus.WAITING:
            return False
        if await self.has_active_children(session, parent):
            return False
        await self.transition(
            session, parent, TaskStatus.PENDING, "All child tasks finished; resuming"
        )
        parent.run_after = None
        # The previous step succeeded: the next step gets a full retry budget.
        parent.attempts = 0
        return True

    async def cancel(self, session: AsyncSession, task: AgentTask, reason: str) -> None:
        if is_terminal(TaskStatus(task.status)):
            raise DomainRuleError(
                f"Task is already {TaskStatus(task.status).value}", "TASK_TERMINAL"
            )
        await self.transition(session, task, TaskStatus.CANCELLED, reason)
        task.finished_at = utcnow()
        task.locked_by = None
        for child in await self.children(session, task):
            if not is_terminal(TaskStatus(child.status)):
                await self.cancel(session, child, "Parent task cancelled")
        await self.resume_parent_if_ready(session, task)

    async def retry(self, session: AsyncSession, task: AgentTask) -> None:
        status = TaskStatus(task.status)
        if status not in (TaskStatus.FAILED, TaskStatus.CANCELLED):
            raise DomainRuleError(
                "Only failed or cancelled tasks can be retried", "TASK_NOT_RETRYABLE"
            )
        await self.transition(session, task, TaskStatus.PENDING, "Manual retry requested")
        task.attempts = 0
        task.error = None
        task.run_after = None
        task.finished_at = None


async def wake_workers() -> None:
    """Best-effort nudge so an idle worker picks up new work immediately."""
    try:
        from app.core.redis import get_redis_client

        client = get_redis_client()
        # redis-py types these as "Awaitable | value" (shared sync/async stubs).
        await client.lpush(WAKEUP_KEY, "1")  # type: ignore[misc, unused-ignore]
        await client.ltrim(WAKEUP_KEY, 0, 0)  # type: ignore[misc, unused-ignore]
    except Exception as exc:  # Redis is an optimisation here, not a dependency
        logger.debug("Task wakeup skipped: %s", exc)


class TaskRunner:
    """Claims and executes agent tasks."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        worker_id: str | None = None,
        runtime: TaskRuntime | None = None,
        llm: LLMProvider | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.worker_id = worker_id or f"{socket.gethostname()}:{os.getpid()}"
        self.settings = settings or get_settings()
        self.runtime = runtime or TaskRuntime(settings=self.settings)
        self._llm = llm

    @property
    def llm(self) -> LLMProvider:
        return self._llm or get_llm_provider()

    # ------------------------------------------------------------------ claiming

    async def _claim(self, session: AsyncSession, task_id: UUID | None = None) -> AgentTask | None:
        now = utcnow()
        query = select(AgentTask.id).where(AgentTask.status == TaskStatus.PENDING)
        if task_id is not None:
            query = query.where(AgentTask.id == task_id)
        else:
            query = query.where((AgentTask.run_after.is_(None)) | (AgentTask.run_after <= now))
        query = query.order_by(AgentTask.priority.desc(), AgentTask.created_at).limit(1)
        if session.bind is not None and session.bind.dialect.name == "postgresql":
            query = query.with_for_update(skip_locked=True)

        candidate = (await session.execute(query)).scalar_one_or_none()
        if candidate is None:
            return None

        claimed = await session.execute(
            update(AgentTask)
            .where(AgentTask.id == candidate, AgentTask.status == TaskStatus.PENDING)
            .values(
                status=TaskStatus.RUNNING,
                attempts=AgentTask.attempts + 1,
                started_at=now,
                heartbeat_at=now,
                locked_by=self.worker_id,
            )
            .execution_options(synchronize_session=False)
        )
        if claimed.rowcount != 1:  # type: ignore[attr-defined, unused-ignore]
            await session.rollback()
            return None

        task = await session.get(AgentTask, candidate, populate_existing=True)
        assert task is not None
        session.add(
            TaskEvent(
                task_id=task.id,
                organization_id=task.organization_id,
                kind="transition",
                from_status=TaskStatus.PENDING.value,
                to_status=TaskStatus.RUNNING.value,
                message=f"Claimed by {self.worker_id} (attempt {task.attempts}/{task.max_attempts})",
            )
        )
        await session.commit()
        return task

    # ----------------------------------------------------------------- execution

    async def run_once(self) -> bool:
        """Claim and execute the next due task. Returns False when the queue is empty."""
        async with self.session_factory() as session:
            task = await self._claim(session)
        if task is None:
            return False
        await self._execute(task.id)
        return True

    async def run_task(self, task_id: UUID) -> bool:
        """Execute one specific pending task (used for inline execution)."""
        async with self.session_factory() as session:
            task = await self._claim(session, task_id)
        if task is None:
            return False
        await self._execute(task.id)
        return True

    async def drain(self, max_tasks: int = 100) -> int:
        """Run due tasks until the queue is empty or ``max_tasks`` have run."""
        executed = 0
        while executed < max_tasks and await self.run_once():
            executed += 1
        return executed

    async def _execute(self, task_id: UUID) -> None:
        async with self.session_factory() as session:
            task = await session.get(AgentTask, task_id)
            if task is None:
                return
            agent_cls = self.runtime.registry.get(task.agent_type)
            if agent_cls is None:
                await self._fail(
                    session, task, f"Unknown agent type '{task.agent_type}'", retry=False
                )
                return

            try:
                payload = agent_cls.input_model.model_validate(task.input)
            except ValidationError as exc:
                await self._fail(session, task, f"Invalid task input: {exc}", retry=False)
                return

            agent = agent_cls()
            tools = ToolExecutor(
                ToolContext(
                    session=session,
                    organization_id=task.organization_id,
                    task_id=task.id,
                    actor_user_id=task.created_by_user_id,
                ),
                allowed=agent_cls.tools,
                agent_name=agent_cls.name,
            )
            ctx = AgentContext(
                session=session, task=task, llm=self.llm, tools=tools, runtime=self.runtime
            )

            try:
                result = await asyncio.wait_for(
                    agent.run(ctx, payload), timeout=self.settings.TASK_TIMEOUT_SECONDS
                )
            except (FatalAgentError, LLMRefusalError, ToolError) as exc:
                await session.rollback()
                await self._fail(session, task_id, str(exc), retry=False)
                return
            except (RetryableAgentError, LLMUnavailableError, TimeoutError) as exc:
                await session.rollback()
                message = "Timed out" if isinstance(exc, TimeoutError) else str(exc)
                await self._fail(session, task_id, message, retry=True)
                return
            except Exception as exc:
                logger.exception("Agent %s crashed on task %s", task.agent_type, task_id)
                await session.rollback()
                await self._fail(session, task_id, f"{type(exc).__name__}: {exc}", retry=True)
                return

            await self._complete(session, task, result)

    async def _reload_for_update(
        self, session: AsyncSession, task_or_id: AgentTask | UUID
    ) -> AgentTask | None:
        task_id = task_or_id.id if isinstance(task_or_id, AgentTask) else task_or_id
        return await session.get(AgentTask, task_id, populate_existing=True, with_for_update=True)

    async def _complete(self, session: AsyncSession, task: AgentTask, result: AgentResult) -> None:
        # Flush the agent's pending writes, then check whether we were cancelled meanwhile.
        await session.flush()
        current = (
            await session.execute(select(AgentTask.status).where(AgentTask.id == task.id))
        ).scalar_one()
        if current != TaskStatus.RUNNING:
            await session.rollback()
            async with self.session_factory() as fresh:
                stale = await fresh.get(AgentTask, task.id)
                if stale is not None:
                    await self.runtime.log(
                        fresh, stale, "Run finished after the task was cancelled; results discarded"
                    )
                    await fresh.commit()
            return

        task.output = {**(task.output or {}), **result.output}
        task.locked_by = None
        task.heartbeat_at = utcnow()
        if result.wait_for_children and await self.runtime.has_active_children(session, task):
            await self.runtime.transition(
                session, task, TaskStatus.WAITING, "Waiting for child tasks"
            )
        elif result.wait_for_children:
            await self.runtime.transition(
                session, task, TaskStatus.WAITING, "Waiting for child tasks"
            )
            await self.runtime.transition(
                session, task, TaskStatus.PENDING, "Children already finished; resuming"
            )
            task.attempts = 0
        else:
            await self.runtime.transition(session, task, TaskStatus.SUCCEEDED, "Completed")
            task.finished_at = utcnow()
            task.error = None
            await self.runtime.resume_parent_if_ready(session, task)
        await session.commit()

    async def _fail(
        self, session: AsyncSession, task_or_id: AgentTask | UUID, message: str, *, retry: bool
    ) -> None:
        task = await self._reload_for_update(session, task_or_id)
        if task is None or task.status != TaskStatus.RUNNING:
            await session.commit()
            return
        task.error = message[:4000]
        task.locked_by = None
        if retry and task.attempts < task.max_attempts:
            delay = self.settings.TASK_RETRY_BASE_SECONDS * (2 ** (task.attempts - 1))
            task.run_after = utcnow() + timedelta(seconds=delay)
            await self.runtime.transition(
                session,
                task,
                TaskStatus.PENDING,
                f"Attempt {task.attempts} failed; retrying in {delay:.0f}s",
                {"error": task.error},
            )
        else:
            await self.runtime.transition(
                session, task, TaskStatus.FAILED, "Failed", {"error": task.error}
            )
            task.finished_at = utcnow()
            await self.runtime.resume_parent_if_ready(session, task)
        await session.commit()

    # ------------------------------------------------------------------ recovery

    async def recover_stale(self) -> int:
        """Re-queue RUNNING tasks whose worker stopped heart-beating (crash, OOM, deploy)."""
        cutoff = utcnow() - timedelta(seconds=self.settings.TASK_STALE_AFTER_SECONDS)
        recovered = 0
        async with self.session_factory() as session:
            result = await session.execute(
                select(AgentTask).where(AgentTask.status == TaskStatus.RUNNING)
            )
            for task in result.scalars().all():
                heartbeat = _as_aware(task.heartbeat_at) or _as_aware(task.started_at)
                if heartbeat is None or heartbeat >= cutoff:
                    continue
                task.locked_by = None
                if task.attempts < task.max_attempts:
                    await self.runtime.transition(
                        session, task, TaskStatus.PENDING, "Worker lost; task re-queued"
                    )
                    task.run_after = None
                else:
                    task.error = "Worker lost and no attempts remain"
                    await self.runtime.transition(session, task, TaskStatus.FAILED, task.error)
                    task.finished_at = utcnow()
                    await self.runtime.resume_parent_if_ready(session, task)
                recovered += 1
            await session.commit()
        return recovered
