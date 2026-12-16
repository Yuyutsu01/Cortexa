"""The /mcp streamable HTTP endpoint: bearer-key auth and JSON-RPC over HTTP."""

import asyncio
from collections.abc import AsyncGenerator
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.enums import McpScope
from app.mcp.server import build_mcp_endpoint
from app.services.mcp_key_service import McpKeyService
from tests.mcp.conftest import create_key
from tests.mcp.test_handlers import add_lead

ACCEPT = {"Accept": "application/json, text/event-stream"}
INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "pytest", "version": "1"},
    },
}


@pytest.fixture
async def mcp_client(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncGenerator[AsyncClient, None]:
    endpoint = build_mcp_endpoint(lambda: session_factory)
    ready, stop = asyncio.Event(), asyncio.Event()

    # pytest-asyncio may tear a fixture down in a different task than it set it up
    # in, and anyio task groups must exit in the task that entered them.
    async def serve() -> None:
        async with endpoint.session_manager.run():
            ready.set()
            await stop.wait()

    runner = asyncio.create_task(serve())
    await ready.wait()
    transport = ASGITransport(app=endpoint)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client
    stop.set()
    await runner


async def rpc(client: AsyncClient, key: str, method: str, params: dict[str, Any]) -> Any:
    res = await client.post(
        "/",
        json={"jsonrpc": "2.0", "id": 2, "method": method, "params": params},
        headers={**ACCEPT, "Authorization": f"Bearer {key}"},
    )
    assert res.status_code == 200, res.text
    return res.json()


@pytest.mark.asyncio
async def test_missing_or_bad_key_is_401(mcp_client: AsyncClient) -> None:
    for headers in ({}, {"Authorization": "Bearer ctx_mcp_wrong"}, {"Authorization": "Basic x"}):
        res = await mcp_client.post("/", json=INIT, headers={**ACCEPT, **headers})
        assert res.status_code == 401
        assert res.headers["www-authenticate"].startswith("Bearer")
        assert res.json()["error"]["code"] == "MCP_UNAUTHORIZED"


@pytest.mark.asyncio
async def test_initialize_and_list_tools_with_read_key(
    mcp_client: AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    org_a: dict[str, Any],
) -> None:
    _, key = await create_key(session_factory, org_a, McpScope.READ)
    init = await mcp_client.post(
        "/", json=INIT, headers={**ACCEPT, "Authorization": f"Bearer {key}"}
    )
    assert init.status_code == 200
    assert init.json()["result"]["serverInfo"]["name"] == "cortexa"
    tools = (await rpc(mcp_client, key, "tools/list", {}))["result"]["tools"]
    names = {t["name"] for t in tools}
    assert "get_lead" in names and "update_lead" not in names


@pytest.mark.asyncio
async def test_call_tool_over_http_returns_structured_result(
    mcp_client: AsyncClient,
    live_client: AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    org_a: dict[str, Any],
) -> None:
    lead_id = await add_lead(live_client, org_a, "dana@initech.io")
    _, key = await create_key(session_factory, org_a, McpScope.READ)
    ok = await rpc(
        mcp_client, key, "tools/call", {"name": "get_lead", "arguments": {"lead_id": lead_id}}
    )
    assert ok["result"]["isError"] is False
    assert ok["result"]["structuredContent"]["email"] == "dana@initech.io"
    denied = await rpc(
        mcp_client, key, "tools/call", {"name": "update_lead", "arguments": {"lead_id": lead_id}}
    )
    assert denied["result"]["isError"] is True
    assert "read-write key" in denied["result"]["content"][0]["text"]


@pytest.mark.asyncio
async def test_revoked_key_rejected_on_next_request(
    mcp_client: AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    org_a: dict[str, Any],
) -> None:
    record, key = await create_key(session_factory, org_a, McpScope.WRITE)
    await rpc(mcp_client, key, "tools/list", {})
    async with session_factory() as session:
        await McpKeyService(session).revoke(org_a["org_id"], record.id, org_a["user_id"])
    res = await mcp_client.post(
        "/", json=INIT, headers={**ACCEPT, "Authorization": f"Bearer {key}"}
    )
    assert res.status_code == 401


@pytest.mark.asyncio
async def test_app_serves_mcp_without_redirect(live_client: AsyncClient) -> None:
    res = await live_client.post("/mcp", json=INIT, headers=ACCEPT)
    assert res.status_code == 401
