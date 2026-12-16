"""Tool registry and executor guarantees: validation, least privilege, audit trail."""

from uuid import uuid4

import pytest
from sqlalchemy import select

import app.tools  # noqa: F401
from app.domain.enums import LeadStatus
from app.models.crm import Lead, ToolInvocation
from app.models.organization import Organization
from app.tools.base import (
    ToolArgumentError,
    ToolContext,
    ToolExecutor,
    ToolNotAllowedError,
    tool_registry,
)


async def setup(session_factory):  # type: ignore[no-untyped-def]
    async with session_factory() as session:
        org = Organization(name="Tools Org", slug=f"tools-{uuid4().hex[:6]}")
        session.add(org)
        await session.flush()
        lead = Lead(
            organization_id=org.id, full_name="Lee Lead", email="lee@acme.io", attributes={}
        )
        session.add(lead)
        await session.commit()
        return org.id, lead.id


def test_every_tool_exports_a_claude_tool_definition() -> None:
    for spec in tool_registry.specs():
        assert spec["name"] and spec["description"]
        assert spec["input_schema"]["type"] == "object"


@pytest.mark.asyncio
async def test_executor_validates_authorises_and_records(session_factory) -> None:  # type: ignore[no-untyped-def]
    org_id, lead_id = await setup(session_factory)
    async with session_factory() as session:
        executor = ToolExecutor(
            ToolContext(session=session, organization_id=org_id),
            allowed=("get_lead", "update_lead"),
            agent_name="t",
        )
        lead = await executor.call("get_lead", lead_id=lead_id)
        assert lead["email"] == "lee@acme.io"

        updated = await executor.call("update_lead", lead_id=lead_id, score=77, attributes={"x": 1})
        assert updated["score"] == 77 and updated["attributes"] == {"x": 1}

        with pytest.raises(ToolArgumentError):
            await executor.call("update_lead", lead_id=lead_id, score=500)
        with pytest.raises(ToolNotAllowedError):
            await executor.call("draft_message", lead_id=lead_id, body="hi")
        await session.commit()

    async with session_factory() as session:
        calls = (
            await session.execute(select(ToolInvocation.tool_name, ToolInvocation.status))
        ).all()
        assert sorted(calls) == [("get_lead", "success"), ("update_lead", "success")]


@pytest.mark.asyncio
async def test_tools_are_tenant_scoped(session_factory) -> None:  # type: ignore[no-untyped-def]
    _, lead_id = await setup(session_factory)
    other_org, _ = await setup(session_factory)
    async with session_factory() as session:
        executor = ToolExecutor(ToolContext(session=session, organization_id=other_org))
        with pytest.raises(Exception, match="not found"):
            await executor.call("get_lead", lead_id=lead_id)


@pytest.mark.asyncio
async def test_status_change_is_recorded(session_factory) -> None:  # type: ignore[no-untyped-def]
    org_id, lead_id = await setup(session_factory)
    async with session_factory() as session:
        executor = ToolExecutor(ToolContext(session=session, organization_id=org_id))
        await executor.call("update_lead", lead_id=lead_id, status="qualified")
        await session.commit()
        lead = await session.get(Lead, lead_id)
        assert lead is not None and lead.status == LeadStatus.QUALIFIED


@pytest.mark.asyncio
async def test_meeting_slots_are_business_days_in_timezone(session_factory) -> None:  # type: ignore[no-untyped-def]
    from datetime import datetime

    org_id, _ = await setup(session_factory)
    async with session_factory() as session:
        executor = ToolExecutor(ToolContext(session=session, organization_id=org_id))
        result = await executor.call(
            "find_meeting_slots", count=3, timezone="Europe/Berlin", duration_minutes=45
        )
    assert len(result["slots"]) == 3
    for slot in result["slots"]:
        start, end = datetime.fromisoformat(slot["start"]), datetime.fromisoformat(slot["end"])
        assert start.weekday() < 5
        assert (end - start).total_seconds() == 45 * 60
        assert start.utcoffset() is not None
