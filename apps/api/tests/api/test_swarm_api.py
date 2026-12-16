"""End-to-end tests for Iterations 4-7 through the HTTP API.

Requests use the API exactly as a client would; agent work is executed by a real
TaskRunner against the same database (offline heuristics, no model calls).
"""

import json
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from tests.conftest import register_and_login

from app.integrations import adapters
from app.integrations.signing import SIGNATURE_HEADER, TIMESTAMP_HEADER, sign, verify
from app.runtime.runner import TaskRunner

PRICING_DOC = (
    "Cortexa Pro costs $49 per seat per month, billed annually. Every plan includes the AI "
    "lead pipeline, unlimited workspaces and email support. Enterprise adds SSO and a "
    "dedicated success manager."
)


async def drain(session_factory) -> int:  # type: ignore[no-untyped-def]
    return await TaskRunner(session_factory, worker_id="test").drain(max_tasks=50)


def base(ws: dict[str, Any]) -> str:
    return f"/api/v1/organizations/{ws['org_id']}"


@pytest.mark.asyncio
async def test_agent_catalog_and_task_validation(
    live_client: AsyncClient, workspace: dict[str, Any]
) -> None:
    h = workspace["headers"]
    agents = (await live_client.get(f"{base(workspace)}/agents", headers=h)).json()["data"]
    names = {a["name"] for a in agents}
    assert {
        "lead_pipeline",
        "lead_enrichment",
        "lead_qualification",
        "follow_up",
        "message_delivery",
    } <= names
    pipeline = next(a for a in agents if a["name"] == "lead_pipeline")
    assert "lead_id" in pipeline["input_schema"]["properties"]

    tools = (await live_client.get(f"{base(workspace)}/tools", headers=h)).json()["data"]
    assert any(t["name"] == "draft_message" and t["mutates"] for t in tools)

    bad = await live_client.post(
        f"{base(workspace)}/tasks", json={"agent_type": "lead_enrichment", "input": {}}, headers=h
    )
    assert bad.status_code == 422
    unknown = await live_client.post(
        f"{base(workspace)}/tasks", json={"agent_type": "nope"}, headers=h
    )
    assert unknown.status_code == 409 and unknown.json()["error"]["code"] == "UNKNOWN_AGENT"


@pytest.mark.asyncio
async def test_full_lead_lifecycle(
    live_client: AsyncClient, workspace: dict[str, Any], session_factory
) -> None:  # type: ignore[no-untyped-def]
    h, b = workspace["headers"], base(workspace)

    # Knowledge base + a sandbox channel for delivery.
    doc = await live_client.post(
        f"{b}/knowledge/documents", json={"title": "Pricing", "content": PRICING_DOC}, headers=h
    )
    assert doc.status_code == 201 and doc.json()["data"]["chunk_count"] >= 1
    sandbox = await live_client.post(
        f"{b}/integrations", json={"name": "Sandbox", "type": "sandbox"}, headers=h
    )
    assert sandbox.status_code == 201

    lead_res = await live_client.post(
        f"{b}/leads",
        json={
            "full_name": "Morgan Lee",
            "email": "morgan@globexlogistics.com",
            "title": "VP of Operations",
        },
        headers=h,
    )
    assert lead_res.status_code == 201
    lead_id = lead_res.json()["data"]["id"]
    dup = await live_client.post(
        f"{b}/leads", json={"full_name": "Dup", "email": "MORGAN@globexlogistics.com"}, headers=h
    )
    assert dup.status_code == 409

    # Inbound email, analysed by the conversation agent.
    interaction = await live_client.post(
        f"{b}/leads/{lead_id}/interactions",
        json={
            "channel": "email",
            "direction": "inbound",
            "subject": "Pricing for our team",
            "body": "We have budget approved and want to replace our tool this quarter. "
            "How much does Cortexa Pro cost per seat? Can we schedule a demo next week?",
            "analyze": True,
        },
        headers=h,
    )
    assert interaction.status_code == 201 and interaction.json()["meta"]["analysis_task_id"]
    assert await drain(session_factory) == 1

    # Run the swarm.
    run = await live_client.post(
        f"{b}/leads/{lead_id}/pipeline", json={"auto_follow_up": True}, headers=h
    )
    assert run.status_code == 202
    pipeline_id = run.json()["data"]["id"]
    # pipeline, enrichment, pipeline, qualification, pipeline, follow_up, meeting, pipeline
    assert await drain(session_factory) == 8

    detail = (await live_client.get(f"{b}/tasks/{pipeline_id}", headers=h)).json()["data"]
    assert detail["status"] == "succeeded"
    assert detail["output"]["actions"] == ["deal_created", "follow_up", "meeting_scheduler"]
    assert [c["agent_type"] for c in detail["children"]] == [
        "lead_enrichment",
        "lead_qualification",
        "follow_up",
        "meeting_scheduler",
    ]
    assert all(c["status"] == "succeeded" for c in detail["children"])
    assert any(e["to_status"] == "waiting" for e in detail["events"])
    assert {c["tool_name"] for c in detail["tool_calls"]} >= {"get_lead", "upsert_deal_for_lead"}

    lead = (await live_client.get(f"{b}/leads/{lead_id}", headers=h)).json()["data"]
    assert lead["status"] == "qualified"
    assert lead["score"] >= 70
    assert lead["attributes"]["enrichment"]["seniority"] == "vp"
    assert lead["attributes"]["conversation"]["requests_meeting"] is True
    assert lead["attributes"]["qualification"]["engine"] == "heuristic"

    deals = (await live_client.get(f"{b}/deals", headers=h)).json()["data"]
    assert (
        len(deals) == 1 and deals[0]["stage"] == "qualification" and deals[0]["lead_id"] == lead_id
    )

    drafts = (await live_client.get(f"{b}/outbox?status=draft", headers=h)).json()["data"]
    assert {d["purpose"] for d in drafts} == {"follow_up", "meeting"}
    follow_up = next(d for d in drafts if d["purpose"] == "follow_up")
    assert "$49" in follow_up["body"], "follow-up should be grounded in the pricing document"
    assert follow_up["to_address"] == "morgan@globexlogistics.com"

    # Context preview shows exactly what agents see.
    context = (
        await live_client.get(f"{b}/leads/{lead_id}/context?query=seat price", headers=h)
    ).json()["data"]
    assert "Morgan Lee" in context["text"] and context["sources"]

    # Human approval gate, then delivery through the sandbox.
    approved = await live_client.post(f"{b}/outbox/{follow_up['id']}/approve", headers=h)
    assert approved.status_code == 200 and approved.json()["data"]["status"] == "approved"
    assert await drain(session_factory) == 1
    sent = (await live_client.get(f"{b}/outbox?status=sent", headers=h)).json()["data"]
    assert [m["id"] for m in sent] == [follow_up["id"]]
    assert sent[0]["delivery"]["adapter"] == "sandbox"
    again = await live_client.post(f"{b}/outbox/{follow_up['id']}/approve", headers=h)
    assert again.status_code == 409

    lead = (await live_client.get(f"{b}/leads/{lead_id}", headers=h)).json()["data"]
    assert lead["status"] == "contacted" and lead["last_contacted_at"]
    timeline = (await live_client.get(f"{b}/leads/{lead_id}/interactions", headers=h)).json()[
        "data"
    ]
    assert timeline[0]["direction"] == "outbound"

    # Revenue intelligence reflects the work.
    summary = (await live_client.get(f"{b}/revenue/summary", headers=h)).json()["data"]
    assert summary["open_pipeline_amount"] > 0
    assert summary["outbox"]["awaiting_approval"] == 1
    assert any(
        a["agent_type"] == "lead_pipeline" and a["success_rate"] == 1.0
        for a in summary["agent_performance"]
    )

    insights = await live_client.post(f"{b}/revenue/insights", headers=h)
    assert insights.status_code == 202
    await drain(session_factory)
    task = (await live_client.get(f"{b}/tasks/{insights.json()['data']['id']}", headers=h)).json()[
        "data"
    ]
    assert task["status"] == "succeeded" and task["output"]["insights"]["headline"]


@pytest.mark.asyncio
async def test_signed_inbound_webhook(
    live_client: AsyncClient, workspace: dict[str, Any], session_factory
) -> None:  # type: ignore[no-untyped-def]
    h, b = workspace["headers"], base(workspace)
    created = (
        await live_client.post(
            f"{b}/integrations", json={"name": "Web form", "type": "inbound_webhook"}, headers=h
        )
    ).json()["data"]
    secret, integration_id = created["signing_secret"], created["id"]
    assert created["inbound_url"].endswith(f"/inbound/{integration_id}")

    listed = (await live_client.get(f"{b}/integrations", headers=h)).json()["data"]
    assert "signing_secret" not in listed[0]

    payload = {
        "email": "sam@initech.com",
        "name": "Sam Carter",
        "company": "Initech",
        "subject": "Demo request",
        "body": "Hi, we'd like a demo and pricing for 30 seats. Our budget is approved for this quarter.",
        "external_id": "form-123",
    }
    body = json.dumps(payload).encode()
    url = f"/api/v1/inbound/{integration_id}"

    unsigned = await live_client.post(
        url, content=body, headers={"Content-Type": "application/json"}
    )
    assert unsigned.status_code == 401
    forged = await live_client.post(
        url, content=body, headers={**sign("wrong", body), "Content-Type": "application/json"}
    )
    assert forged.status_code == 401
    stale = await live_client.post(
        url,
        content=body,
        headers={**sign(secret, body, timestamp=1), "Content-Type": "application/json"},
    )
    assert stale.status_code == 401

    ok = await live_client.post(
        url, content=body, headers={**sign(secret, body), "Content-Type": "application/json"}
    )
    assert ok.status_code == 202, ok.text
    data = ok.json()["data"]
    assert data["lead_created"] and len(data["task_ids"]) == 2

    replay = await live_client.post(
        url, content=body, headers={**sign(secret, body), "Content-Type": "application/json"}
    )
    assert replay.json()["data"]["duplicate"] is True

    invalid = json.dumps({"email": "not-an-email", "body": ""}).encode()
    bad = await live_client.post(
        url, content=invalid, headers={**sign(secret, invalid), "Content-Type": "application/json"}
    )
    assert bad.status_code == 422

    await drain(session_factory)
    lead = (await live_client.get(f"{b}/leads/{data['lead_id']}", headers=h)).json()["data"]
    assert lead["source"] == "inbound:email"
    assert lead["attributes"]["conversation"]["intent"] in {"meeting_request", "purchase_intent"}
    assert lead["status"] == "qualified"


@pytest.mark.asyncio
async def test_crm_sync_posts_signed_events(
    live_client: AsyncClient,
    workspace: dict[str, Any],
    session_factory,
    monkeypatch: pytest.MonkeyPatch,  # type: ignore[no-untyped-def]
) -> None:
    h, b = workspace["headers"], base(workspace)
    received: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        received.append(request)
        return httpx.Response(200, json={"ok": True})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        adapters.httpx,
        "AsyncClient",
        lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw),
    )

    crm = (
        await live_client.post(
            f"{b}/integrations",
            json={
                "name": "CRM",
                "type": "crm_webhook",
                "config": {"url": "https://crm.example.com/hooks"},
            },
            headers=h,
        )
    ).json()["data"]
    assert crm["config"]["url"].startswith("…")  # secrets are masked

    lead_id = (await live_client.post(f"{b}/leads", json={"full_name": "Ada"}, headers=h)).json()[
        "data"
    ]["id"]
    await live_client.patch(f"{b}/leads/{lead_id}", json={"status": "qualified"}, headers=h)
    deal = (
        await live_client.post(
            f"{b}/deals", json={"name": "Ada deal", "amount": "5000", "lead_id": lead_id}, headers=h
        )
    ).json()["data"]

    assert await drain(session_factory) == 2
    events = [json.loads(r.content)["event"] for r in received]
    assert sorted(events) == ["deal.created", "lead.status_changed"]
    for request in received:
        verify(
            crm["signing_secret"],
            request.content,
            request.headers[TIMESTAMP_HEADER],
            request.headers[SIGNATURE_HEADER],
        )

    await live_client.patch(f"{b}/deals/{deal['id']}", json={"stage": "won"}, headers=h)
    await drain(session_factory)
    lead = (await live_client.get(f"{b}/leads/{lead_id}", headers=h)).json()["data"]
    assert lead["status"] == "converted"
    assert json.loads(received[-1].content)["data"]["previous_stage"] == "prospecting"


@pytest.mark.asyncio
async def test_revenue_summary_math(live_client: AsyncClient, workspace: dict[str, Any]) -> None:
    h, b = workspace["headers"], base(workspace)
    for name, amount, stage in [
        ("A", "10000", "proposal"),
        ("B", "20000", "negotiation"),
        ("C", "5000", "won"),
        ("D", "3000", "lost"),
    ]:
        res = await live_client.post(
            f"{b}/deals", json={"name": name, "amount": amount, "stage": stage}, headers=h
        )
        assert res.status_code == 201
    summary = (await live_client.get(f"{b}/revenue/summary", headers=h)).json()["data"]
    assert summary["open_pipeline_amount"] == 30000
    assert summary["weighted_forecast"] == 10000 * 0.5 + 20000 * 0.75
    assert summary["won_amount_90d"] == 5000 and summary["win_rate"] == 0.5
    stages = {p["stage"]: p for p in summary["pipeline"]}
    assert stages["negotiation"]["count"] == 1 and stages["negotiation"]["weighted_amount"] == 15000


@pytest.mark.asyncio
async def test_rbac_and_tenant_isolation(
    live_client: AsyncClient, workspace: dict[str, Any]
) -> None:
    h, b = workspace["headers"], base(workspace)
    viewer = await register_and_login(live_client, "viewer@cortexa.ai")
    await live_client.post(
        f"{b}/members", json={"email": "viewer@cortexa.ai", "role": "viewer"}, headers=h
    )
    member = await register_and_login(live_client, "member@cortexa.ai")
    await live_client.post(
        f"{b}/members", json={"email": "member@cortexa.ai", "role": "member"}, headers=h
    )
    outsider = await register_and_login(live_client, "outsider@cortexa.ai")

    assert (await live_client.get(f"{b}/leads", headers=viewer)).status_code == 200
    assert (
        await live_client.post(f"{b}/leads", json={"full_name": "X"}, headers=viewer)
    ).status_code == 403
    assert (
        await live_client.post(f"{b}/leads", json={"full_name": "X"}, headers=member)
    ).status_code == 201
    assert (
        await live_client.post(
            f"{b}/integrations", json={"name": "S", "type": "sandbox"}, headers=member
        )
    ).status_code == 403
    assert (await live_client.get(f"{b}/leads", headers=outsider)).status_code == 403
    assert (await live_client.get(f"{b}/revenue/summary", headers=outsider)).status_code == 403

    other = await live_client.post(
        "/api/v1/organizations", json={"name": "Other", "slug": "other-co"}, headers=outsider
    )
    other_lead = (
        await live_client.post(
            f"/api/v1/organizations/{other.json()['data']['id']}/leads",
            json={"full_name": "Theirs"},
            headers=outsider,
        )
    ).json()["data"]
    assert (await live_client.get(f"{b}/leads/{other_lead['id']}", headers=h)).status_code == 404
