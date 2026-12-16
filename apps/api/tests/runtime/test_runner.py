"""Integration tests for the agent task runner."""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.base import (
    Agent,
    AgentContext,
    AgentRegistry,
    AgentResult,
    FatalAgentError,
    RetryableAgentError,
)
from app.core.config import get_settings
from app.domain.enums import TaskStatus
from app.models.agent_task import AgentTask, TaskEvent
from app.models.organization import Organization
from app.runtime.runner import TaskRunner, TaskRuntime

registry = AgentRegistry()
CALLS: dict[str, int] = {}


class Payload(BaseModel):
    value: int = 1


@registry.register
class EchoAgent(Agent[Payload]):
    name = "echo"
    title = "Echo"
    description = "Returns its input doubled"
    input_model = Payload

    async def run(self, ctx: AgentContext, payload: Payload) -> AgentResult:
        await ctx.log("echoing", value=payload.value)
        return AgentResult.done(doubled=payload.value * 2)


@registry.register
class FlakyAgent(Agent[Payload]):
    name = "flaky"
    title = "Flaky"
    description = "Fails transiently until the given attempt"
    input_model = Payload

    async def run(self, ctx: AgentContext, payload: Payload) -> AgentResult:
        CALLS[str(ctx.task.id)] = CALLS.get(str(ctx.task.id), 0) + 1
        if ctx.task.attempts < payload.value:
            raise RetryableAgentError("upstream unavailable")
        return AgentResult.done(succeeded_on=ctx.task.attempts)


@registry.register
class BrokenAgent(Agent[Payload]):
    name = "broken"
    title = "Broken"
    description = "Writes then fails fatally; its write must be rolled back"
    input_model = Payload

    async def run(self, ctx: AgentContext, payload: Payload) -> AgentResult:
        org = await ctx.session.get(Organization, ctx.organization_id)
        assert org is not None
        org.name = "SHOULD BE ROLLED BACK"
        await ctx.session.flush()
        raise FatalAgentError("record missing")


@registry.register
class SlowAgent(Agent[Payload]):
    name = "slow"
    title = "Slow"
    description = "Sleeps longer than the timeout"
    input_model = Payload

    async def run(self, ctx: AgentContext, payload: Payload) -> AgentResult:
        await asyncio.sleep(5)
        return AgentResult.done()


@registry.register
class ParentAgent(Agent[Payload]):
    name = "parent"
    title = "Parent"
    description = "Fans out to children, then sums their outputs"
    input_model = Payload

    async def run(self, ctx: AgentContext, payload: Payload) -> AgentResult:
        if not ctx.state.get("spawned"):
            for i in range(payload.value):
                await ctx.spawn("echo", {"value": i + 1})
            ctx.set_state(spawned=True)
            return AgentResult.wait(stage="fan-out")
        children = await ctx.children()
        total = sum((c.output or {}).get("doubled", 0) for c in children)
        return AgentResult.done(
            stage="done", total=total, child_statuses=[c.status.value for c in children]
        )


def make_runtime() -> TaskRuntime:
    return TaskRuntime(registry=registry)


def make_runner(factory: async_sessionmaker[AsyncSession], **overrides: float) -> TaskRunner:
    settings = get_settings().model_copy(update={"TASK_RETRY_BASE_SECONDS": 0.0, **overrides})
    return TaskRunner(
        factory, worker_id="test-worker", runtime=TaskRuntime(registry, settings), settings=settings
    )


async def make_org(factory: async_sessionmaker[AsyncSession]) -> UUID:
    async with factory() as session:
        org = Organization(name="Runtime Org", slug=f"runtime-{uuid4().hex[:8]}")
        session.add(org)
        await session.commit()
        return org.id


async def enqueue(
    factory: async_sessionmaker[AsyncSession], org_id: UUID, agent: str, **payload: int
) -> UUID:
    async with factory() as session:
        task = await make_runtime().create_task(
            session, organization_id=org_id, agent_type=agent, payload=payload
        )
        await session.commit()
        return task.id


async def load(factory: async_sessionmaker[AsyncSession], task_id: UUID) -> AgentTask:
    async with factory() as session:
        task = await session.get(AgentTask, task_id)
        assert task is not None
        return task


async def transitions(factory: async_sessionmaker[AsyncSession], task_id: UUID) -> list[str]:
    async with factory() as session:
        rows = await session.execute(
            select(TaskEvent.to_status)
            .where(TaskEvent.task_id == task_id, TaskEvent.kind == "transition")
            .order_by(TaskEvent.created_at, TaskEvent.id)
        )
        return [r for (r,) in rows.all()]


@pytest.mark.asyncio
async def test_successful_task_records_output_and_history(session_factory) -> None:  # type: ignore[no-untyped-def]
    org_id = await make_org(session_factory)
    task_id = await enqueue(session_factory, org_id, "echo", value=21)

    assert await make_runner(session_factory).drain() == 1

    task = await load(session_factory, task_id)
    assert task.status == TaskStatus.SUCCEEDED
    assert task.output == {"doubled": 42}
    assert task.attempts == 1
    assert task.finished_at is not None
    assert await transitions(session_factory, task_id) == ["running", "succeeded"]


@pytest.mark.asyncio
async def test_transient_failures_retry_until_success(session_factory) -> None:  # type: ignore[no-untyped-def]
    org_id = await make_org(session_factory)
    task_id = await enqueue(session_factory, org_id, "flaky", value=3)

    await make_runner(session_factory).drain()

    task = await load(session_factory, task_id)
    assert task.status == TaskStatus.SUCCEEDED
    assert task.attempts == 3
    assert task.output == {"succeeded_on": 3}
    assert await transitions(session_factory, task_id) == [
        "running",
        "pending",
        "running",
        "pending",
        "running",
        "succeeded",
    ]


@pytest.mark.asyncio
async def test_retries_are_bounded_by_max_attempts(session_factory) -> None:  # type: ignore[no-untyped-def]
    org_id = await make_org(session_factory)
    task_id = await enqueue(session_factory, org_id, "flaky", value=99)

    await make_runner(session_factory).drain()

    task = await load(session_factory, task_id)
    assert task.status == TaskStatus.FAILED
    assert task.attempts == task.max_attempts == 3
    assert task.error == "upstream unavailable"


@pytest.mark.asyncio
async def test_retry_backoff_delays_the_next_attempt(session_factory) -> None:  # type: ignore[no-untyped-def]
    org_id = await make_org(session_factory)
    task_id = await enqueue(session_factory, org_id, "flaky", value=2)

    runner = make_runner(session_factory, TASK_RETRY_BASE_SECONDS=60.0)
    assert await runner.drain() == 1  # first attempt fails, retry scheduled a minute out
    task = await load(session_factory, task_id)
    assert task.status == TaskStatus.PENDING
    assert task.run_after is not None
    assert await runner.drain() == 0  # not due yet


@pytest.mark.asyncio
async def test_fatal_failure_rolls_back_agent_writes(session_factory) -> None:  # type: ignore[no-untyped-def]
    org_id = await make_org(session_factory)
    task_id = await enqueue(session_factory, org_id, "broken")

    await make_runner(session_factory).drain()

    task = await load(session_factory, task_id)
    assert task.status == TaskStatus.FAILED
    assert task.attempts == 1  # fatal errors are not retried
    async with session_factory() as session:
        org = await session.get(Organization, org_id)
        assert org is not None and org.name == "Runtime Org"


@pytest.mark.asyncio
async def test_timeout_counts_as_retryable_failure(session_factory) -> None:  # type: ignore[no-untyped-def]
    org_id = await make_org(session_factory)
    task_id = await enqueue(session_factory, org_id, "slow")

    await make_runner(session_factory, TASK_TIMEOUT_SECONDS=0.05).drain()

    task = await load(session_factory, task_id)
    assert task.status == TaskStatus.FAILED
    assert task.attempts == 3
    assert task.error == "Timed out"


@pytest.mark.asyncio
async def test_parent_waits_for_children_then_resumes(session_factory) -> None:  # type: ignore[no-untyped-def]
    org_id = await make_org(session_factory)
    parent_id = await enqueue(session_factory, org_id, "parent", value=3)

    executed = await make_runner(session_factory).drain()

    assert executed == 5  # parent, 3 children, parent again
    parent = await load(session_factory, parent_id)
    assert parent.status == TaskStatus.SUCCEEDED
    assert parent.output is not None
    assert parent.output["total"] == 2 + 4 + 6
    assert parent.output["child_statuses"] == ["succeeded"] * 3
    assert await transitions(session_factory, parent_id) == [
        "running",
        "waiting",
        "pending",
        "running",
        "succeeded",
    ]


@pytest.mark.asyncio
async def test_cancel_cascades_to_children(session_factory) -> None:  # type: ignore[no-untyped-def]
    org_id = await make_org(session_factory)
    parent_id = await enqueue(session_factory, org_id, "parent", value=2)
    runner = make_runner(session_factory)
    assert await runner.run_once()  # parent fans out and waits

    async with session_factory() as session:
        parent = await session.get(AgentTask, parent_id)
        assert parent is not None and parent.status == TaskStatus.WAITING
        await make_runtime().cancel(session, parent, "user cancelled")
        await session.commit()

    assert await runner.drain() == 0  # children were cancelled before running
    async with session_factory() as session:
        statuses = (
            (
                await session.execute(
                    select(AgentTask.status).where(AgentTask.parent_id == parent_id)
                )
            )
            .scalars()
            .all()
        )
    assert statuses == [TaskStatus.CANCELLED, TaskStatus.CANCELLED]


@pytest.mark.asyncio
async def test_manual_retry_requeues_failed_task(session_factory) -> None:  # type: ignore[no-untyped-def]
    org_id = await make_org(session_factory)
    task_id = await enqueue(session_factory, org_id, "broken")
    runner = make_runner(session_factory)
    await runner.drain()

    async with session_factory() as session:
        task = await session.get(AgentTask, task_id)
        assert task is not None
        await make_runtime().retry(session, task)
        await session.commit()

    task = await load(session_factory, task_id)
    assert task.status == TaskStatus.PENDING and task.attempts == 0 and task.error is None


@pytest.mark.asyncio
async def test_stale_running_task_is_requeued(session_factory) -> None:  # type: ignore[no-untyped-def]
    org_id = await make_org(session_factory)
    task_id = await enqueue(session_factory, org_id, "echo")
    async with session_factory() as session:
        task = await session.get(AgentTask, task_id)
        assert task is not None
        task.status = TaskStatus.RUNNING
        task.attempts = 1
        task.heartbeat_at = datetime.now(UTC) - timedelta(hours=1)
        await session.commit()

    runner = make_runner(session_factory)
    assert await runner.recover_stale() == 1
    assert await runner.drain() == 1
    assert (await load(session_factory, task_id)).status == TaskStatus.SUCCEEDED


@pytest.mark.asyncio
async def test_concurrent_runners_never_double_execute(session_factory) -> None:  # type: ignore[no-untyped-def]
    org_id = await make_org(session_factory)
    task_ids = [await enqueue(session_factory, org_id, "flaky", value=1) for _ in range(6)]
    runners = [make_runner(session_factory) for _ in range(3)]

    await asyncio.gather(*(r.drain() for r in runners))

    for task_id in task_ids:
        assert CALLS[str(task_id)] == 1
        assert (await load(session_factory, task_id)).status == TaskStatus.SUCCEEDED


def test_unknown_agent_rejected_at_enqueue() -> None:
    from app.runtime.runner import UnknownAgentError

    with pytest.raises(UnknownAgentError):
        make_runtime().validate_input("does-not-exist", {})


@registry.register
class ResumeThenFlakyAgent(Agent[Payload]):
    name = "resume_then_flaky"
    title = "Resume then flaky"
    description = "Waits on children several times, then fails transiently once"
    input_model = Payload

    async def run(self, ctx: AgentContext, payload: Payload) -> AgentResult:
        rounds = int(ctx.state.get("rounds", 0))
        if rounds < payload.value:
            await ctx.spawn("echo", {"value": rounds})
            ctx.set_state(rounds=rounds + 1)
            return AgentResult.wait()
        if not ctx.state.get("failed_once"):
            ctx.task.state = {**ctx.task.state}  # failure rolls this back anyway
            CALLS[f"final-{ctx.task.id}"] = CALLS.get(f"final-{ctx.task.id}", 0) + 1
            if CALLS[f"final-{ctx.task.id}"] == 1:
                raise RetryableAgentError("transient failure after resuming")
        return AgentResult.done(rounds=rounds)


@pytest.mark.asyncio
async def test_resumes_do_not_consume_the_retry_budget(session_factory) -> None:  # type: ignore[no-untyped-def]
    """Regression: each resume used to count as an attempt, so a long orchestration
    exhausted max_attempts and a single later failure became fatal."""
    org_id = await make_org(session_factory)
    task_id = await enqueue(session_factory, org_id, "resume_then_flaky", value=4)

    await make_runner(session_factory).drain()

    task = await load(session_factory, task_id)
    assert task.status == TaskStatus.SUCCEEDED, task.error
    assert task.output == {"rounds": 4}
    assert task.attempts == 2  # the final step: one transient failure, then success
