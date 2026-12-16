"""Fixtures for MCP tests: two organizations, each with an owner, plus key helpers."""

from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.enums import McpScope
from app.models.mcp import McpAccessKey
from app.schemas.mcp import McpKeyCreate
from app.services.mcp_key_service import McpKeyService
from tests.conftest import register_and_login


async def make_org(client: AsyncClient, email: str, slug: str) -> dict[str, Any]:
    headers = await register_and_login(client, email)
    res = await client.post(
        "/api/v1/organizations", json={"name": slug.title(), "slug": slug}, headers=headers
    )
    me = await client.get("/api/v1/auth/me", headers=headers)
    return {
        "org_id": UUID(res.json()["data"]["id"]),
        "user_id": UUID(me.json()["data"]["id"]),
        "headers": headers,
    }


@pytest.fixture
async def org_a(live_client: AsyncClient) -> dict[str, Any]:
    return await make_org(live_client, "alice@acme.io", "acme")


@pytest.fixture
async def org_b(live_client: AsyncClient) -> dict[str, Any]:
    return await make_org(live_client, "bob@globex.io", "globex")


async def create_key(
    session_factory: async_sessionmaker[AsyncSession],
    org: dict[str, Any],
    scope: McpScope = McpScope.READ,
    name: str = "laptop",
) -> tuple[McpAccessKey, str]:
    async with session_factory() as session:
        return await McpKeyService(session).create(
            org["org_id"], org["user_id"], McpKeyCreate(name=name, scope=scope)
        )
