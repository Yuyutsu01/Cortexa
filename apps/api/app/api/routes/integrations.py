"""Integration, Inbound Webhook, Outbox and Revenue Routes."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Query, Request, status
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    MANAGE_ROLES,
    WRITE_ROLES,
    TenantContext,
    get_db,
    get_tenant_context,
    require_roles,
)
from app.domain.enums import MessageStatus
from app.integrations.signing import SIGNATURE_HEADER, TIMESTAMP_HEADER
from app.runtime.dispatch import dispatch_pending_tasks
from app.schemas.common import DataResponse, PaginatedResponse, PaginationMeta, PaginationParams
from app.schemas.integration import (
    InboundMessage,
    IntegrationCreate,
    IntegrationRead,
    IntegrationUpdate,
    IntegrationWithSecret,
    OutboundRead,
    OutboundUpdate,
)
from app.schemas.task import TaskRead
from app.services.integration_service import IntegrationService, OutboxService
from app.services.revenue_service import RevenueService
from app.services.task_service import TaskService

router = APIRouter(prefix="/organizations/{organization_id}", tags=["Integrations & Revenue"])
inbound_router = APIRouter(tags=["Inbound Webhooks"])


def _with_secret(integration: Any) -> IntegrationWithSecret:
    base = IntegrationRead.from_model(integration)
    return IntegrationWithSecret(
        **base.model_dump(exclude={"inbound_url"}), signing_secret=integration.signing_secret
    )


@router.get(
    "/integrations", response_model=DataResponse[list[IntegrationRead]], summary="List Integrations"
)
async def list_integrations(
    tenant: TenantContext = Depends(get_tenant_context),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[list[IntegrationRead]]:
    items = await IntegrationService(session).list(tenant.organization_id)
    return DataResponse(data=[IntegrationRead.from_model(i) for i in items])


@router.post(
    "/integrations",
    response_model=DataResponse[IntegrationWithSecret],
    status_code=status.HTTP_201_CREATED,
    summary="Create Integration",
)
async def create_integration(
    request: IntegrationCreate,
    tenant: TenantContext = Depends(require_roles(*MANAGE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[IntegrationWithSecret]:
    """The signing secret is returned only here and on rotation; store it securely."""
    integration = await IntegrationService(session).create(
        tenant.organization_id, tenant.current_user.id, request
    )
    return DataResponse(data=_with_secret(integration))


@router.patch(
    "/integrations/{integration_id}",
    response_model=DataResponse[IntegrationRead],
    summary="Update Integration",
)
async def update_integration(
    integration_id: UUID,
    request: IntegrationUpdate,
    tenant: TenantContext = Depends(require_roles(*MANAGE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[IntegrationRead]:
    integration = await IntegrationService(session).update(
        tenant.organization_id, integration_id, tenant.current_user.id, request
    )
    return DataResponse(data=IntegrationRead.from_model(integration))


@router.post(
    "/integrations/{integration_id}/rotate-secret",
    response_model=DataResponse[IntegrationWithSecret],
    summary="Rotate Signing Secret",
)
async def rotate_secret(
    integration_id: UUID,
    tenant: TenantContext = Depends(require_roles(*MANAGE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[IntegrationWithSecret]:
    integration = await IntegrationService(session).rotate_secret(
        tenant.organization_id, integration_id, tenant.current_user.id
    )
    return DataResponse(data=_with_secret(integration))


@router.delete(
    "/integrations/{integration_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete Integration",
)
async def delete_integration(
    integration_id: UUID,
    tenant: TenantContext = Depends(require_roles(*MANAGE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> None:
    await IntegrationService(session).delete(
        tenant.organization_id, integration_id, tenant.current_user.id
    )


@inbound_router.post(
    "/inbound/{integration_id}",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Receive Inbound Message (signed webhook)",
)
async def receive_inbound(
    integration_id: UUID,
    request: Request,
    background: BackgroundTasks,
    timestamp: str | None = Header(default=None, alias=TIMESTAMP_HEADER),
    signature: str | None = Header(default=None, alias=SIGNATURE_HEADER),
    session: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Public endpoint authenticated by HMAC signature instead of a user token."""
    body = await request.body()
    service = IntegrationService(session)
    integration = await service.authenticate_inbound(integration_id, body, timestamp, signature)
    try:
        message = InboundMessage.model_validate_json(body)
    except ValidationError as exc:
        raise RequestValidationError(exc.errors()) from exc
    result = await service.receive(integration, message)
    if not result["duplicate"]:
        background.add_task(dispatch_pending_tasks)
    return {"data": result}


@router.get(
    "/outbox", response_model=PaginatedResponse[OutboundRead], summary="List Outbound Messages"
)
async def list_outbox(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    status_filter: MessageStatus | None = Query(default=None, alias="status"),
    lead_id: UUID | None = Query(default=None),
    tenant: TenantContext = Depends(get_tenant_context),
    session: AsyncSession = Depends(get_db),
) -> PaginatedResponse[OutboundRead]:
    items, total = await OutboxService(session).list(
        tenant.organization_id,
        PaginationParams(page=page, page_size=page_size),
        status_filter,
        lead_id,
    )
    return PaginatedResponse(
        data=[OutboundRead.model_validate(m) for m in items],
        pagination=PaginationMeta.create(page=page, page_size=page_size, total_items=total),
    )


@router.patch(
    "/outbox/{message_id}", response_model=DataResponse[OutboundRead], summary="Edit Draft"
)
async def edit_draft(
    message_id: UUID,
    request: OutboundUpdate,
    tenant: TenantContext = Depends(require_roles(*WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[OutboundRead]:
    message = await OutboxService(session).edit(tenant.organization_id, message_id, request)
    return DataResponse(data=OutboundRead.model_validate(message))


@router.post(
    "/outbox/{message_id}/approve",
    response_model=DataResponse[OutboundRead],
    summary="Approve & Send",
)
async def approve_message(
    message_id: UUID,
    background: BackgroundTasks,
    tenant: TenantContext = Depends(require_roles(*WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[OutboundRead]:
    """Human approval gate: queues delivery through the channel integration."""
    message, task = await OutboxService(session).approve(
        tenant.organization_id, message_id, tenant.current_user.id
    )
    background.add_task(dispatch_pending_tasks)
    return DataResponse(
        data=OutboundRead.model_validate(message), meta={"delivery_task_id": str(task.id)}
    )


@router.post(
    "/outbox/{message_id}/discard",
    response_model=DataResponse[OutboundRead],
    summary="Discard Draft",
)
async def discard_message(
    message_id: UUID,
    tenant: TenantContext = Depends(require_roles(*WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[OutboundRead]:
    message = await OutboxService(session).discard(
        tenant.organization_id, message_id, tenant.current_user.id
    )
    return DataResponse(data=OutboundRead.model_validate(message))


@router.get(
    "/revenue/summary",
    response_model=DataResponse[dict[str, Any]],
    summary="Revenue Intelligence Summary",
)
async def revenue_summary(
    tenant: TenantContext = Depends(get_tenant_context),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[dict[str, Any]]:
    return DataResponse(data=await RevenueService(session).summary(tenant.organization_id))


@router.post(
    "/revenue/insights",
    response_model=DataResponse[TaskRead],
    status_code=status.HTTP_202_ACCEPTED,
    summary="Generate Revenue Insights",
)
async def revenue_insights(
    background: BackgroundTasks,
    tenant: TenantContext = Depends(require_roles(*WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[TaskRead]:
    service = TaskService(session)
    async with service.transaction():
        task = await service.enqueue(
            tenant.organization_id, tenant.current_user.id, "revenue_insights", {}
        )
    background.add_task(dispatch_pending_tasks)
    return DataResponse(data=TaskRead.model_validate(task))
