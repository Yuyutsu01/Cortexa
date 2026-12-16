"""MCP key management over the REST API: RBAC, one-time secrets, tenant isolation."""

from typing import Any

import pytest
from httpx import AsyncClient

from tests.conftest import register_and_login


def keys_url(org: dict[str, Any]) -> str:
    return f"/api/v1/organizations/{org['org_id']}/mcp/keys"


@pytest.mark.asyncio
async def test_admin_creates_key_and_secret_is_not_listed(
    live_client: AsyncClient, org_a: dict[str, Any]
) -> None:
    res = await live_client.post(
        keys_url(org_a), json={"name": "Claude Desktop", "scope": "write"}, headers=org_a["headers"]
    )
    assert res.status_code == 201
    created = res.json()["data"]
    assert created["key"].startswith("ctx_mcp_")
    assert created["scope"] == "write" and created["is_active"] is True

    listed = (await live_client.get(keys_url(org_a), headers=org_a["headers"])).json()["data"]
    assert [k["id"] for k in listed] == [created["id"]]
    assert "key" not in listed[0] and "key_hash" not in listed[0]
    assert listed[0]["key_prefix"] == created["key"][:12]


@pytest.mark.asyncio
async def test_scope_defaults_to_read_and_name_is_required(
    live_client: AsyncClient, org_a: dict[str, Any]
) -> None:
    res = await live_client.post(keys_url(org_a), json={"name": "cli"}, headers=org_a["headers"])
    assert res.json()["data"]["scope"] == "read"
    bad = await live_client.post(keys_url(org_a), json={"name": ""}, headers=org_a["headers"])
    assert bad.status_code == 422


@pytest.mark.asyncio
async def test_member_cannot_create_or_revoke(
    live_client: AsyncClient, org_a: dict[str, Any]
) -> None:
    key = (
        await live_client.post(keys_url(org_a), json={"name": "x"}, headers=org_a["headers"])
    ).json()["data"]
    member = await register_and_login(live_client, "member@acme.io")
    await live_client.post(
        f"/api/v1/organizations/{org_a['org_id']}/members",
        json={"email": "member@acme.io", "role": "member"},
        headers=org_a["headers"],
    )
    assert (await live_client.get(keys_url(org_a), headers=member)).status_code == 200
    assert (
        await live_client.post(keys_url(org_a), json={"name": "y"}, headers=member)
    ).status_code == 403
    assert (
        await live_client.post(f"{keys_url(org_a)}/{key['id']}/revoke", headers=member)
    ).status_code == 403


@pytest.mark.asyncio
async def test_revoke_marks_inactive(live_client: AsyncClient, org_a: dict[str, Any]) -> None:
    key = (
        await live_client.post(keys_url(org_a), json={"name": "x"}, headers=org_a["headers"])
    ).json()["data"]
    res = await live_client.post(f"{keys_url(org_a)}/{key['id']}/revoke", headers=org_a["headers"])
    assert res.status_code == 200
    assert res.json()["data"]["is_active"] is False
    assert res.json()["data"]["revoked_at"] is not None


@pytest.mark.asyncio
async def test_other_org_cannot_see_or_revoke_keys(
    live_client: AsyncClient, org_a: dict[str, Any], org_b: dict[str, Any]
) -> None:
    key = (
        await live_client.post(keys_url(org_a), json={"name": "x"}, headers=org_a["headers"])
    ).json()["data"]
    assert (await live_client.get(keys_url(org_a), headers=org_b["headers"])).status_code == 403
    own = await live_client.post(f"{keys_url(org_b)}/{key['id']}/revoke", headers=org_b["headers"])
    assert own.status_code == 404
