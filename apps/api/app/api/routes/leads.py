"""Lead, Interaction and Deal Routes."""

from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import WRITE_ROLES, TenantContext, get_db, get_tenant_context, require_roles
from app.domain.enums import DealStage, LeadStatus
from app.rag.context import build_lead_context
from app.runtime.dispatch import dispatch_pending_tasks
from app.schemas.common import (
    DataResponse,
    PaginatedResponse,
    PaginationMeta,
    PaginationParams,
    SortParams,
)
from app.schemas.crm import (
    DealCreate,
    DealRead,
    DealUpdate,
    InteractionCreate,
    InteractionRead,
    LeadCreate,
    LeadRead,
    LeadUpdate,
    PipelineRequest,
)
from app.schemas.task import TaskRead
from app.services.lead_service import DealService, LeadService

router = APIRouter(prefix="/organizations/{organization_id}", tags=["CRM"])


@router.post(
    "/leads",
    response_model=DataResponse[LeadRead],
    status_code=status.HTTP_201_CREATED,
    summary="Create Lead",
)
async def create_lead(
    request: LeadCreate,
    background: BackgroundTasks,
    tenant: TenantContext = Depends(require_roles(*WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[LeadRead]:
    lead, task = await LeadService(session).create(
        tenant.organization_id, tenant.current_user.id, request
    )
    if task is not None:
        background.add_task(dispatch_pending_tasks)
    return DataResponse(
        data=LeadRead.model_validate(lead),
        meta={"pipeline_task_id": str(task.id)} if task else None,
    )


@router.get("/leads", response_model=PaginatedResponse[LeadRead], summary="List Leads")
async def list_leads(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    sort_by: str = Query(default="created_at"),
    order: Literal["asc", "desc"] = Query(default="desc"),
    status_filter: LeadStatus | None = Query(default=None, alias="status"),
    q: str | None = Query(
        default=None, max_length=100, description="Search name, email or company"
    ),
    min_score: int | None = Query(default=None, ge=0, le=100),
    tenant: TenantContext = Depends(get_tenant_context),
    session: AsyncSession = Depends(get_db),
) -> PaginatedResponse[LeadRead]:
    leads, total = await LeadService(session).list(
        tenant.organization_id,
        PaginationParams(page=page, page_size=page_size),
        SortParams(sort_by=sort_by, order=order),
        status=status_filter,
        query=q,
        min_score=min_score,
    )
    return PaginatedResponse(
        data=[LeadRead.model_validate(lead) for lead in leads],
        pagination=PaginationMeta.create(page=page, page_size=page_size, total_items=total),
    )


@router.get("/leads/{lead_id}", response_model=DataResponse[LeadRead], summary="Get Lead")
async def get_lead(
    lead_id: UUID,
    tenant: TenantContext = Depends(get_tenant_context),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[LeadRead]:
    return DataResponse(
        data=LeadRead.model_validate(
            await LeadService(session).get(tenant.organization_id, lead_id)
        )
    )


@router.patch("/leads/{lead_id}", response_model=DataResponse[LeadRead], summary="Update Lead")
async def update_lead(
    lead_id: UUID,
    request: LeadUpdate,
    background: BackgroundTasks,
    tenant: TenantContext = Depends(require_roles(*WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[LeadRead]:
    lead = await LeadService(session).update(
        tenant.organization_id, lead_id, tenant.current_user.id, request
    )
    background.add_task(dispatch_pending_tasks)  # CRM sync events, if any
    return DataResponse(data=LeadRead.model_validate(lead))


@router.delete("/leads/{lead_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete Lead")
async def delete_lead(
    lead_id: UUID,
    tenant: TenantContext = Depends(require_roles(*WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> None:
    await LeadService(session).delete(tenant.organization_id, lead_id, tenant.current_user.id)


@router.get(
    "/leads/{lead_id}/interactions",
    response_model=DataResponse[list[InteractionRead]],
    summary="Lead Timeline",
)
async def list_interactions(
    lead_id: UUID,
    tenant: TenantContext = Depends(get_tenant_context),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[list[InteractionRead]]:
    items = await LeadService(session).list_interactions(tenant.organization_id, lead_id)
    return DataResponse(data=[InteractionRead.model_validate(i) for i in items])


@router.post(
    "/leads/{lead_id}/interactions",
    response_model=DataResponse[InteractionRead],
    status_code=status.HTTP_201_CREATED,
    summary="Log Interaction",
)
async def add_interaction(
    lead_id: UUID,
    request: InteractionCreate,
    background: BackgroundTasks,
    tenant: TenantContext = Depends(require_roles(*WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[InteractionRead]:
    item, task = await LeadService(session).add_interaction(
        tenant.organization_id, lead_id, tenant.current_user.id, request
    )
    if task is not None:
        background.add_task(dispatch_pending_tasks)
    return DataResponse(
        data=InteractionRead.model_validate(item),
        meta={"analysis_task_id": str(task.id)} if task else None,
    )


@router.post(
    "/leads/{lead_id}/pipeline",
    response_model=DataResponse[TaskRead],
    status_code=status.HTTP_202_ACCEPTED,
    summary="Run AI Lead Pipeline",
)
async def run_pipeline(
    lead_id: UUID,
    background: BackgroundTasks,
    request: PipelineRequest | None = None,
    tenant: TenantContext = Depends(require_roles(*WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[TaskRead]:
    task = await LeadService(session).run_pipeline(
        tenant.organization_id,
        tenant.current_user.id,
        lead_id,
        (request or PipelineRequest()).auto_follow_up,
    )
    background.add_task(dispatch_pending_tasks)
    return DataResponse(data=TaskRead.model_validate(task))


@router.get(
    "/leads/{lead_id}/context",
    response_model=DataResponse[dict[str, Any]],
    summary="Agent Context Preview",
)
async def lead_context(
    lead_id: UUID,
    query: str | None = Query(default=None, max_length=500),
    max_chars: int = Query(default=6000, ge=1000, le=40000),
    tenant: TenantContext = Depends(get_tenant_context),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[dict[str, Any]]:
    """Exactly what agents see about this lead (profile, memory, conversation, knowledge)."""
    lead = await LeadService(session).get(tenant.organization_id, lead_id)
    context = await build_lead_context(
        session, tenant.organization_id, lead, query=query, max_chars=max_chars
    )
    return DataResponse(data=context.as_dict())


@router.post(
    "/deals",
    response_model=DataResponse[DealRead],
    status_code=status.HTTP_201_CREATED,
    summary="Create Deal",
)
async def create_deal(
    request: DealCreate,
    background: BackgroundTasks,
    tenant: TenantContext = Depends(require_roles(*WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[DealRead]:
    deal = await DealService(session).create(
        tenant.organization_id, tenant.current_user.id, request
    )
    background.add_task(dispatch_pending_tasks)
    return DataResponse(data=DealRead.model_validate(deal))


@router.get("/deals", response_model=PaginatedResponse[DealRead], summary="List Deals")
async def list_deals(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    sort_by: str = Query(default="created_at"),
    order: Literal["asc", "desc"] = Query(default="desc"),
    stage: DealStage | None = Query(default=None),
    lead_id: UUID | None = Query(default=None),
    tenant: TenantContext = Depends(get_tenant_context),
    session: AsyncSession = Depends(get_db),
) -> PaginatedResponse[DealRead]:
    deals, total = await DealService(session).list(
        tenant.organization_id,
        PaginationParams(page=page, page_size=page_size),
        SortParams(sort_by=sort_by, order=order),
        stage=stage,
        lead_id=lead_id,
    )
    return PaginatedResponse(
        data=[DealRead.model_validate(d) for d in deals],
        pagination=PaginationMeta.create(page=page, page_size=page_size, total_items=total),
    )


@router.patch("/deals/{deal_id}", response_model=DataResponse[DealRead], summary="Update Deal")
async def update_deal(
    deal_id: UUID,
    request: DealUpdate,
    background: BackgroundTasks,
    tenant: TenantContext = Depends(require_roles(*WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[DealRead]:
    deal = await DealService(session).update(
        tenant.organization_id, deal_id, tenant.current_user.id, request
    )
    background.add_task(dispatch_pending_tasks)
    return DataResponse(data=DealRead.model_validate(deal))


@router.delete("/deals/{deal_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete Deal")
async def delete_deal(
    deal_id: UUID,
    tenant: TenantContext = Depends(require_roles(*WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> None:
    await DealService(session).delete(tenant.organization_id, deal_id, tenant.current_user.id)
