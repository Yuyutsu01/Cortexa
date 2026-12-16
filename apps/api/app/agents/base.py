"""Agent Contract.

An agent is a small, typed unit of sales work (enrich a lead, draft a follow-up…).
It receives validated input, a tenant-scoped :class:`AgentContext`, and returns an
:class:`AgentResult`. Agents never commit: the runtime commits the agent's writes
together with the task's status transition, or rolls everything back on failure.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar, Generic, TypeVar
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.llm.provider import LLMProvider
from app.models.agent_task import AgentTask
from app.tools.base import ToolExecutor

if TYPE_CHECKING:
    from app.runtime.runner import TaskRuntime

InputT = TypeVar("InputT", bound=BaseModel)


class AgentError(Exception):
    """Base class for agent failures."""


class RetryableAgentError(AgentError):
    """A transient failure (dependency down, rate limit). The runtime retries with backoff."""


class FatalAgentError(AgentError):
    """A permanent failure (bad input, missing record). Retrying will not help."""


@dataclass
class AgentResult:
    """What an agent run produced.

    ``wait_for_children`` parks the task in WAITING until every child task it
    spawned reaches a terminal state; the runtime then re-queues it so the agent
    can continue with the children's outputs (see the orchestrator).
    """

    output: dict[str, Any] = field(default_factory=dict)
    wait_for_children: bool = False

    @classmethod
    def done(cls, **output: Any) -> "AgentResult":
        return cls(output=output)

    @classmethod
    def wait(cls, **output: Any) -> "AgentResult":
        return cls(output=output, wait_for_children=True)


@dataclass
class AgentContext:
    """Everything an agent may use during one run."""

    session: AsyncSession
    task: AgentTask
    llm: LLMProvider
    tools: ToolExecutor
    runtime: "TaskRuntime"

    @property
    def organization_id(self) -> UUID:
        return self.task.organization_id

    @property
    def state(self) -> dict[str, Any]:
        """Persistent scratch state, kept across resumptions of the same task."""
        return self.task.state

    def set_state(self, **values: Any) -> None:
        # Reassign so SQLAlchemy notices the JSON column change.
        self.task.state = {**self.task.state, **values}

    async def log(self, message: str, **data: Any) -> None:
        await self.runtime.log(self.session, self.task, message, data or None)

    async def spawn(
        self,
        agent_type: str,
        payload: dict[str, Any],
        *,
        subject_type: str | None = None,
        subject_id: str | None = None,
        priority: int | None = None,
    ) -> AgentTask:
        """Queue a child task; use ``AgentResult.wait()`` to resume when it finishes."""
        return await self.runtime.spawn_child(
            self.session,
            self.task,
            agent_type,
            payload,
            subject_type=subject_type or self.task.subject_type,
            subject_id=subject_id or self.task.subject_id,
            priority=self.task.priority if priority is None else priority,
        )

    async def children(self) -> list[AgentTask]:
        return await self.runtime.children(self.session, self.task)


class Agent(ABC, Generic[InputT]):
    """Base class for all agents."""

    name: ClassVar[str]
    title: ClassVar[str]
    description: ClassVar[str]
    input_model: ClassVar[type[BaseModel]]
    tools: ClassVar[tuple[str, ...]] = ()
    subject_type: ClassVar[str | None] = None

    @abstractmethod
    async def run(self, ctx: AgentContext, payload: InputT) -> AgentResult:
        """Do the work."""

    @classmethod
    def describe(cls) -> dict[str, Any]:
        schema = cls.input_model.model_json_schema()
        schema.pop("title", None)
        return {
            "name": cls.name,
            "title": cls.title,
            "description": cls.description,
            "input_schema": schema,
            "tools": list(cls.tools),
            "subject_type": cls.subject_type,
        }


class AgentRegistry:
    """Name → agent class lookup."""

    def __init__(self) -> None:
        self._agents: dict[str, type[Agent[Any]]] = {}

    def register(self, agent_cls: type[Agent[Any]]) -> type[Agent[Any]]:
        existing = self._agents.get(agent_cls.name)
        if existing is not None and existing is not agent_cls:
            raise ValueError(f"Agent '{agent_cls.name}' is already registered")
        self._agents[agent_cls.name] = agent_cls
        return agent_cls

    def unregister(self, name: str) -> None:
        self._agents.pop(name, None)

    def get(self, name: str) -> type[Agent[Any]] | None:
        return self._agents.get(name)

    def names(self) -> list[str]:
        return sorted(self._agents)

    def describe(self) -> list[dict[str, Any]]:
        return [self._agents[n].describe() for n in self.names()]


agent_registry = AgentRegistry()


def register_agent(agent_cls: type[Agent[Any]]) -> type[Agent[Any]]:
    """Class decorator adding an agent to the global registry."""
    return agent_registry.register(agent_cls)
