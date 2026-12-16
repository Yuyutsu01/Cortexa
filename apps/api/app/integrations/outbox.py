"""Transactional Outbox for CRM Synchronisation.

When a lead or deal changes, a ``crm_sync`` task is queued for every active CRM
webhook integration *in the same database transaction* as the change itself. The
event can therefore never be lost (change committed, event dropped) or phantom
(event sent, change rolled back); delivery retries are handled by the runtime.
"""

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import IntegrationStatus, IntegrationType
from app.models.integration import Integration


async def queue_crm_sync(
    session: AsyncSession,
    organization_id: UUID,
    event: str,
    payload: dict[str, Any],
    *,
    subject_type: str | None = None,
    subject_id: str | None = None,
) -> int:
    """Queue one ``crm_sync`` task per active CRM integration. Returns how many."""
    from app.runtime.runner import TaskRuntime

    result = await session.execute(
        select(Integration.id).where(
            Integration.organization_id == organization_id,
            Integration.type == IntegrationType.CRM_WEBHOOK,
            Integration.status == IntegrationStatus.ACTIVE,
        )
    )
    integration_ids = result.scalars().all()
    runtime = TaskRuntime()
    for integration_id in integration_ids:
        await runtime.create_task(
            session,
            organization_id=organization_id,
            agent_type="crm_sync",
            payload={"integration_id": str(integration_id), "event": event, "payload": payload},
            subject_type=subject_type,
            subject_id=subject_id,
            max_attempts=5,
        )
    return len(integration_ids)
