"""MCP Tool Catalog.

Maps Cortexa's tool registry onto MCP tool definitions. Non-mutating tools need a
``read`` key; tools that change data, and starting agents, need a ``write`` key.
"""

from typing import Any

from mcp import types

import app.agents  # noqa: F401  (registers the built-in agents)
import app.tools  # noqa: F401  (registers the built-in tools)
from app.agents.base import agent_registry
from app.domain.enums import McpScope
from app.tools.base import UnknownToolError, tool_registry

# Infrastructure agents run only from Cortexa's own workflows (approved outbox
# messages, CRM sync events), never on request from an outside client.
MCP_EXCLUDED_AGENTS = frozenset({"message_delivery", "crm_sync"})

GET_TASK = "get_task"
RUN_AGENT = "run_agent"


def startable_agents() -> list[str]:
    return [n for n in agent_registry.names() if n not in MCP_EXCLUDED_AGENTS]


def _extra_tools() -> dict[str, tuple[McpScope, str, dict[str, Any]]]:
    return {
        GET_TASK: (
            McpScope.READ,
            "Get an agent task's status, result, events and tool calls.",
            {
                "type": "object",
                "properties": {"task_id": {"type": "string", "format": "uuid"}},
                "required": ["task_id"],
            },
        ),
        RUN_AGENT: (
            McpScope.WRITE,
            "Start a Cortexa agent (for example lead_pipeline or lead_qualification) and "
            "return its task id. Poll get_task for the outcome. Messages agents draft wait "
            "in the outbox for a person to approve.",
            {
                "type": "object",
                "properties": {
                    "agent_type": {"type": "string", "enum": startable_agents()},
                    "input": {
                        "type": "object",
                        "description": 'Agent input, e.g. {"lead_id": "..."}',
                    },
                },
                "required": ["agent_type"],
            },
        ),
    }


def tool_scope(name: str) -> McpScope:
    extra = _extra_tools()
    if name in extra:
        return extra[name][0]
    return McpScope.WRITE if tool_registry.get(name).mutates else McpScope.READ


def allows(key_scope: McpScope, tool: McpScope) -> bool:
    return key_scope == McpScope.WRITE or tool == McpScope.READ


def describe() -> list[tuple[str, str, McpScope, dict[str, Any]]]:
    """(name, description, scope, input schema) for every MCP tool."""
    items = []
    for name in tool_registry.names():
        spec = tool_registry.get(name).spec()
        items.append((name, spec["description"], tool_scope(name), spec["input_schema"]))
    for name, (scope, description, schema) in _extra_tools().items():
        items.append((name, description, scope, schema))
    return items


def tool_definitions(scope: McpScope) -> list[types.Tool]:
    return [
        types.Tool(
            name=name,
            description=description,
            inputSchema=schema,
            annotations=types.ToolAnnotations(readOnlyHint=tool == McpScope.READ),
        )
        for name, description, tool, schema in describe()
        if allows(scope, tool)
    ]


def is_known(name: str) -> bool:
    try:
        tool_scope(name)
    except UnknownToolError:
        return False
    return True
