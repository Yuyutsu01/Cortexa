"""Tool Registry Foundations.

A *tool* is the only way an agent changes the world: reading or updating a lead,
logging an interaction, searching knowledge, drafting a message. Centralising
side effects in tools gives three guarantees:

* **Validation** – arguments are parsed by the tool's Pydantic model before running.
* **Least privilege** – an agent may only call the tools it declares.
* **Observability** – every call is recorded as a ``ToolInvocation`` with timing.

Tool specs are exported in Claude's tool-definition format (``input_schema``) so a
model-driven agent can be handed the same registry.
"""

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, ClassVar, Generic, TypeVar
from uuid import UUID

from pydantic import BaseModel, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import CortexaException
from app.models.crm import ToolInvocation

ArgsT = TypeVar("ArgsT", bound=BaseModel)


class ToolError(CortexaException):
    """Base class for tool failures surfaced to agents."""

    def __init__(self, message: str, code: str = "TOOL_ERROR") -> None:
        super().__init__(message=message, code=code, status_code=400)


class ToolNotAllowedError(ToolError):
    def __init__(self, tool: str, agent: str | None) -> None:
        super().__init__(
            f"Agent '{agent}' is not permitted to call tool '{tool}'", "TOOL_FORBIDDEN"
        )


class UnknownToolError(ToolError):
    def __init__(self, tool: str) -> None:
        super().__init__(f"Unknown tool '{tool}'", "TOOL_UNKNOWN")


class ToolArgumentError(ToolError):
    def __init__(self, tool: str, detail: str) -> None:
        super().__init__(f"Invalid arguments for '{tool}': {detail}", "TOOL_BAD_ARGUMENTS")


@dataclass
class ToolContext:
    """Tenant-scoped execution context handed to every tool."""

    session: AsyncSession
    organization_id: UUID
    task_id: UUID | None = None
    actor_user_id: UUID | None = None
    mcp_key_id: UUID | None = None


class Tool(ABC, Generic[ArgsT]):
    """A typed, tenant-scoped capability that agents can invoke."""

    name: ClassVar[str]
    description: ClassVar[str]
    args_model: ClassVar[type[BaseModel]]
    mutates: ClassVar[bool] = False

    @abstractmethod
    async def invoke(self, ctx: ToolContext, args: ArgsT) -> dict[str, Any]:
        """Run the tool and return a JSON-serialisable result."""

    @classmethod
    def spec(cls) -> dict[str, Any]:
        """Tool definition in Claude's Messages API format."""
        schema = cls.args_model.model_json_schema()
        schema.pop("title", None)
        return {"name": cls.name, "description": cls.description, "input_schema": schema}


class ToolRegistry:
    """Name → tool class lookup."""

    def __init__(self) -> None:
        self._tools: dict[str, type[Tool[Any]]] = {}

    def register(self, tool_cls: type[Tool[Any]]) -> type[Tool[Any]]:
        if tool_cls.name in self._tools and self._tools[tool_cls.name] is not tool_cls:
            raise ValueError(f"Tool '{tool_cls.name}' is already registered")
        self._tools[tool_cls.name] = tool_cls
        return tool_cls

    def get(self, name: str) -> type[Tool[Any]]:
        try:
            return self._tools[name]
        except KeyError:
            raise UnknownToolError(name) from None

    def names(self) -> list[str]:
        return sorted(self._tools)

    def specs(self, names: list[str] | tuple[str, ...] | None = None) -> list[dict[str, Any]]:
        selected = sorted(self._tools) if names is None else list(names)
        return [self.get(n).spec() | {"mutates": self.get(n).mutates} for n in selected]


tool_registry = ToolRegistry()


def register_tool(tool_cls: type[Tool[Any]]) -> type[Tool[Any]]:
    """Class decorator adding a tool to the global registry."""
    return tool_registry.register(tool_cls)


class ToolExecutor:
    """Validates, authorises, runs and records tool calls for one agent task."""

    def __init__(
        self,
        ctx: ToolContext,
        allowed: tuple[str, ...] | None = None,
        agent_name: str | None = None,
        registry: ToolRegistry = tool_registry,
    ) -> None:
        self.ctx = ctx
        self.allowed = set(allowed) if allowed is not None else None
        self.agent_name = agent_name
        self.registry = registry

    async def call(self, name: str, /, **arguments: Any) -> dict[str, Any]:
        # ``name`` is positional-only so a tool argument called "name" cannot clash.

        tool_cls = self.registry.get(name)
        if self.allowed is not None and name not in self.allowed:
            raise ToolNotAllowedError(name, self.agent_name)
        try:
            args = tool_cls.args_model.model_validate(arguments)
        except ValidationError as exc:
            raise ToolArgumentError(name, exc.errors()[0].get("msg", str(exc))) from exc

        started = time.perf_counter()
        invocation = ToolInvocation(
            organization_id=self.ctx.organization_id,
            task_id=self.ctx.task_id,
            mcp_key_id=self.ctx.mcp_key_id,
            tool_name=name,
            arguments=args.model_dump(mode="json"),
        )
        try:
            result = await tool_cls().invoke(self.ctx, args)
        except Exception as exc:
            invocation.status = "error"
            invocation.error = str(exc)[:2000]
            invocation.duration_ms = int((time.perf_counter() - started) * 1000)
            self.ctx.session.add(invocation)
            raise
        invocation.status = "success"
        invocation.result = result
        invocation.duration_ms = int((time.perf_counter() - started) * 1000)
        self.ctx.session.add(invocation)
        return result
