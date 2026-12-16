"""MCP access keys: one-time plaintext, hashed storage, revocation, usage tracking."""

from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.exceptions import ResourceNotFoundError
from app.domain.enums import McpScope
from app.services.mcp_key_service import McpKeyService, hash_key
from tests.mcp.conftest import create_key


@pytest.mark.asyncio
async def test_create_returns_plaintext_once_and_stores_hash(
    session_factory: async_sessionmaker[AsyncSession], org_a: dict[str, Any]
) -> None:
    key, plaintext = await create_key(session_factory, org_a, McpScope.WRITE)
    assert plaintext.startswith("ctx_mcp_")
    assert len(plaintext) > 40
    assert key.key_hash == hash_key(plaintext)
    assert plaintext not in (key.key_hash, key.key_prefix)
    assert key.key_prefix == plaintext[:12]
    assert key.scope == McpScope.WRITE
    assert key.is_active


@pytest.mark.asyncio
async def test_authenticate_accepts_active_and_rejects_revoked_or_unknown(
    session_factory: async_sessionmaker[AsyncSession], org_a: dict[str, Any]
) -> None:
    key, plaintext = await create_key(session_factory, org_a)
    async with session_factory() as session:
        service = McpKeyService(session)
        found = await service.authenticate(plaintext)
        assert found is not None and found.id == key.id
        assert await service.authenticate("ctx_mcp_nope") is None
        assert await service.authenticate("") is None
        await service.revoke(org_a["org_id"], key.id, org_a["user_id"])
    async with session_factory() as session:
        assert await McpKeyService(session).authenticate(plaintext) is None


@pytest.mark.asyncio
async def test_revoke_other_org_key_is_not_found(
    session_factory: async_sessionmaker[AsyncSession],
    org_a: dict[str, Any],
    org_b: dict[str, Any],
) -> None:
    key, _ = await create_key(session_factory, org_a)
    async with session_factory() as session:
        with pytest.raises(ResourceNotFoundError):
            await McpKeyService(session).revoke(org_b["org_id"], key.id, org_b["user_id"])


@pytest.mark.asyncio
async def test_touch_updates_usage(
    session_factory: async_sessionmaker[AsyncSession], org_a: dict[str, Any]
) -> None:
    key, plaintext = await create_key(session_factory, org_a)
    async with session_factory() as session:
        service = McpKeyService(session)
        found = await service.authenticate(plaintext)
        assert found is not None
        await service.touch(found)
        await session.commit()
    async with session_factory() as session:
        items = await McpKeyService(session).list(org_a["org_id"])
        assert items[0].call_count == 1
        assert items[0].last_used_at is not None
