"""MCP catalog and handlers: scopes, tenant isolation, recording, agents, resources."""

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.enums import McpScope
from app.mcp import catalog, handlers
from app.mcp.handlers import McpCallError
from app.models.crm import Lead, ToolInvocation
from app.models.mcp import McpAccessKey
from tests.mcp.conftest import create_key


async def add_lead(client: AsyncClient, org: dict[str, Any], email: str) -> str:
    res = await client.post(
        f"/api/v1/organizations/{org['org_id']}/leads",
        json={"full_name": "Dana Buyer", "email": email, "company": "Initech"},
        headers=org["headers"],
    )
    assert res.status_code == 201, res.text
    return str(res.json()["data"]["id"])


async def add_doc(client: AsyncClient, org: dict[str, Any], title: str) -> str:
    res = await client.post(
        f"/api/v1/organizations/{org['org_id']}/knowledge/documents",
        json={"title": title, "content": f"{title}: Cortexa Pro costs $49 per seat."},
        headers=org["headers"],
    )
    assert res.status_code == 201, res.text
    return str(res.json()["data"]["id"])


async def call(
    factory: async_sessionmaker[AsyncSession], key: McpAccessKey, name: str, args: dict[str, Any]
) -> dict[str, Any]:
    async with factory() as session:
        return await handlers.call_tool(session, key, name, args)


def tool_names(scope: McpScope) -> set[str]:
    return {t.name for t in catalog.tool_definitions(scope)}


def test_read_scope_lists_only_read_tools() -> None:
    names = tool_names(McpScope.READ)
    assert {"get_lead", "search_knowledge", "revenue_snapshot", "get_task"} <= names
    assert not names & {"update_lead", "log_interaction", "draft_message", "run_agent"}


def test_write_scope_lists_all_tools() -> None:
    tools = {t.name: t for t in catalog.tool_definitions(McpScope.WRITE)}
    assert len(tools) == 12
    agent_enum = tools["run_agent"].inputSchema["properties"]["agent_type"]["enum"]
    assert "lead_pipeline" in agent_enum
    assert not set(agent_enum) & {"message_delivery", "crm_sync"}
    assert catalog.tool_scope("update_lead") == McpScope.WRITE
    assert catalog.tool_scope("get_lead") == McpScope.READ


@pytest.mark.asyncio
async def test_read_key_cannot_call_mutating_tool(
    live_client: AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    org_a: dict[str, Any],
) -> None:
    lead_id = await add_lead(live_client, org_a, "dana@initech.io")
    key, _ = await create_key(session_factory, org_a, McpScope.READ)
    with pytest.raises(McpCallError, match="read-write key"):
        await call(session_factory, key, "update_lead", {"lead_id": lead_id, "score": 99})
    async with session_factory() as session:
        lead = await session.scalar(select(Lead).where(Lead.email == "dana@initech.io"))
        assert lead is not None and lead.score != 99


@pytest.mark.asyncio
async def test_cross_tenant_lead_is_not_found(
    live_client: AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    org_a: dict[str, Any],
    org_b: dict[str, Any],
) -> None:
    lead_id = await add_lead(live_client, org_a, "dana@initech.io")
    key_b, _ = await create_key(session_factory, org_b, McpScope.WRITE)
    with pytest.raises(McpCallError, match="not found"):
        await call(session_factory, key_b, "get_lead", {"lead_id": lead_id})


@pytest.mark.asyncio
async def test_bad_arguments_raise_call_error(
    session_factory: async_sessionmaker[AsyncSession], org_a: dict[str, Any]
) -> None:
    key, _ = await create_key(session_factory, org_a)
    with pytest.raises(McpCallError, match="Invalid arguments"):
        await call(session_factory, key, "get_lead", {"lead_id": "x"})
    with pytest.raises(McpCallError, match="Unknown tool"):
        await call(session_factory, key, "drop_tables", {})


@pytest.mark.asyncio
async def test_run_agent_rejects_system_agent(
    session_factory: async_sessionmaker[AsyncSession], org_a: dict[str, Any]
) -> None:
    key, _ = await create_key(session_factory, org_a, McpScope.WRITE)
    with pytest.raises(McpCallError, match="lead_pipeline"):
        await call(session_factory, key, "run_agent", {"agent_type": "crm_sync", "input": {}})
    with pytest.raises(McpCallError):
        await call(session_factory, key, "run_agent", {"agent_type": "nope", "input": {}})


@pytest.mark.asyncio
async def test_call_is_recorded_with_key(
    live_client: AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    org_a: dict[str, Any],
) -> None:
    lead_id = await add_lead(live_client, org_a, "dana@initech.io")
    key, _ = await create_key(session_factory, org_a)
    result = await call(session_factory, key, "get_lead", {"lead_id": lead_id})
    assert result["email"] == "dana@initech.io"
    with pytest.raises(McpCallError):
        await call(session_factory, key, "get_lead", {"lead_id": "x"})
    async with session_factory() as session:
        rows = (
            await session.scalars(select(ToolInvocation).where(ToolInvocation.mcp_key_id == key.id))
        ).all()
        assert sorted(r.status for r in rows) == ["error", "success"]
        stored = await session.get(McpAccessKey, key.id)
        assert stored is not None and stored.call_count == 2


@pytest.mark.asyncio
async def test_run_agent_then_get_task(
    live_client: AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    org_a: dict[str, Any],
) -> None:
    lead_id = await add_lead(live_client, org_a, "dana@initech.io")
    key, _ = await create_key(session_factory, org_a, McpScope.WRITE)
    started = await call(
        session_factory,
        key,
        "run_agent",
        {"agent_type": "lead_qualification", "input": {"lead_id": lead_id}},
    )
    assert started["agent_type"] == "lead_qualification"
    read_key, _ = await create_key(session_factory, org_a, McpScope.READ, name="ro")
    task = await call(session_factory, read_key, "get_task", {"task_id": started["task_id"]})
    assert task["id"] == started["task_id"] and task["status"] == "pending"


@pytest.mark.asyncio
async def test_knowledge_resources_are_org_scoped(
    live_client: AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    org_a: dict[str, Any],
    org_b: dict[str, Any],
) -> None:
    await add_doc(live_client, org_a, "Pricing")
    other = await add_doc(live_client, org_b, "Globex secrets")
    key, _ = await create_key(session_factory, org_a)
    async with session_factory() as session:
        resources = await handlers.list_resources(session, key)
        assert [r.name for r in resources] == ["Pricing"]
        text = await handlers.read_resource(session, key, str(resources[0].uri))
        assert "$49" in text
        with pytest.raises(McpCallError):
            await handlers.read_resource(session, key, f"cortexa://knowledge/{other}")
        with pytest.raises(McpCallError):
            await handlers.read_resource(session, key, "cortexa://knowledge/not-a-uuid")


@pytest.mark.asyncio
async def test_server_info_endpoint(live_client: AsyncClient, org_a: dict[str, Any]) -> None:
    res = await live_client.get(
        f"/api/v1/organizations/{org_a['org_id']}/mcp/info", headers=org_a["headers"]
    )
    info = res.json()["data"]
    assert info["endpoint"].endswith("/mcp")
    scopes = {t["name"]: t["scope"] for t in info["tools"]}
    assert scopes["get_lead"] == "read" and scopes["run_agent"] == "write"
    assert "crm_sync" not in info["agents"]


@pytest.mark.asyncio
async def test_tool_argument_called_name_is_passed_through(
    live_client: AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    org_a: dict[str, Any],
) -> None:
    lead_id = await add_lead(live_client, org_a, "dana@initech.io")
    key, _ = await create_key(session_factory, org_a, McpScope.WRITE)
    result = await call(
        session_factory,
        key,
        "upsert_deal_for_lead",
        {"lead_id": lead_id, "name": "Initech expansion", "amount": "12000"},
    )
    assert "Initech expansion" in str(result)
