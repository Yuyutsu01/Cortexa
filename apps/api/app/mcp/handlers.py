"""MCP Request Handlers (transport-independent).

Each call runs inside the access key's organization through the same ToolExecutor
agents use, so arguments are validated, data stays tenant-scoped and every call is
recorded as a ToolInvocation attributed to the key.
"""

import time
from typing import Any
from uuid import UUID

from mcp import types
from pydantic import AnyUrl, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import CortexaException
from app.mcp import catalog
from app.models.crm import ToolInvocation
from app.models.knowledge import KnowledgeDocument
from app.models.mcp import McpAccessKey
from app.runtime.dispatch import dispatch_pending_tasks
from app.services.mcp_key_service import McpKeyService
from app.services.task_service import TaskService
from app.tools.base import ToolContext, ToolExecutor

RESOURCE_PREFIX = "cortexa://knowledge/"
MAX_RESOURCES = 200


class McpCallError(Exception):
    """A failure reported to the MCP client as a tool error, never an HTTP 500."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def _uuid(value: Any, field: str) -> UUID:
    try:
        return UUID(str(value))
    except ValueError:
        raise McpCallError(f"Invalid arguments: '{field}' must be a UUID") from None


async def _run(session: AsyncSession, key: McpAccessKey, name: str, args: dict[str, Any]) -> Any:
    if not catalog.is_known(name):
        raise McpCallError(f"Unknown tool '{name}'")
    if not catalog.allows(key.scope, catalog.tool_scope(name)):
        raise McpCallError(f"Tool '{name}' requires a read-write key")

    if name == catalog.GET_TASK:
        task_id = _uuid(args.get("task_id"), "task_id")
        detail = await TaskService(session).detail(key.organization_id, task_id)
        return detail.model_dump(mode="json")

    if name == catalog.RUN_AGENT:
        agent_type = args.get("agent_type")
        allowed = catalog.startable_agents()
        if agent_type not in allowed:
            raise McpCallError(
                f"Agent '{agent_type}' cannot be started over MCP. Allowed: {', '.join(allowed)}"
            )
        payload = args.get("input") or {}
        if not isinstance(payload, dict):
            raise McpCallError("Invalid arguments: 'input' must be an object")
        task = await TaskService(session).enqueue(
            key.organization_id, key.created_by_user_id, str(agent_type), payload
        )
        return {"task_id": str(task.id), "status": task.status.value, "agent_type": agent_type}

    ctx = ToolContext(
        session=session,
        organization_id=key.organization_id,
        actor_user_id=key.created_by_user_id,
        mcp_key_id=key.id,
    )
    return await ToolExecutor(ctx).call(name, **args)


async def call_tool(
    session: AsyncSession, key: McpAccessKey, name: str, arguments: dict[str, Any]
) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        result = await _run(session, key, name, arguments)
    except (CortexaException, McpCallError, ValidationError) as exc:
        await session.rollback()
        message = exc.message if isinstance(exc, CortexaException | McpCallError) else str(exc)
        await _record_failure(session, key, name, arguments, message, started)
        raise McpCallError(message) from exc
    except Exception:
        await session.rollback()
        await _record_failure(session, key, name, arguments, "Internal error", started)
        raise
    await McpKeyService(session).touch(await _reload(session, key))
    await session.commit()
    if name == catalog.RUN_AGENT:
        await dispatch_pending_tasks()
    return result if isinstance(result, dict) else {"result": result}


async def _reload(session: AsyncSession, key: McpAccessKey) -> McpAccessKey:
    return await session.get(McpAccessKey, key.id) or key


async def _record_failure(
    session: AsyncSession,
    key: McpAccessKey,
    name: str,
    arguments: dict[str, Any],
    message: str,
    started: float,
) -> None:
    # Registry tools record their own failures inside the executor, but that record
    # was rolled back with the rest of the unit of work; write a fresh one.
    session.add(
        ToolInvocation(
            organization_id=key.organization_id,
            mcp_key_id=key.id,
            tool_name=name[:64],
            arguments=arguments if isinstance(arguments, dict) else {},
            status="error",
            error=message[:2000],
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
    )
    await McpKeyService(session).touch(await _reload(session, key))
    await session.commit()


async def list_resources(session: AsyncSession, key: McpAccessKey) -> list[types.Resource]:
    docs = await session.scalars(
        select(KnowledgeDocument)
        .where(
            KnowledgeDocument.organization_id == key.organization_id,
            KnowledgeDocument.is_deleted.is_(False),
        )
        .order_by(KnowledgeDocument.created_at.desc())
        .limit(MAX_RESOURCES)
    )
    return [
        types.Resource(
            uri=AnyUrl(f"{RESOURCE_PREFIX}{d.id}"),
            name=d.title,
            description=f"Knowledge base document ({d.source})",
            mimeType="text/plain",
        )
        for d in docs
    ]


async def read_resource(session: AsyncSession, key: McpAccessKey, uri: str) -> str:
    if not uri.startswith(RESOURCE_PREFIX):
        raise McpCallError(f"Unknown resource '{uri}'")
    try:
        doc_id = UUID(uri.removeprefix(RESOURCE_PREFIX))
    except ValueError:
        raise McpCallError(f"Unknown resource '{uri}'") from None
    doc = await session.scalar(
        select(KnowledgeDocument).where(
            KnowledgeDocument.id == doc_id,
            KnowledgeDocument.organization_id == key.organization_id,
            KnowledgeDocument.is_deleted.is_(False),
        )
    )
    if doc is None:
        raise McpCallError(f"Resource '{uri}' not found")
    return doc.content
