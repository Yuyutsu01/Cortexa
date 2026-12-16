"""Agent Runtime Routes: agent catalog, tool registry, and task lifecycle."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.base import agent_registry
from app.api.deps import WRITE_ROLES, TenantContext, get_db, get_tenant_context, require_roles
from app.domain.enums import TaskStatus
from app.runtime.dispatch import dispatch_pending_tasks
from app.schemas.common import (
    DataResponse,
    PaginatedResponse,
    PaginationMeta,
    PaginationParams,
    SortParams,
)
from app.schemas.task import (
    AgentDescriptor,
    TaskCreate,
    TaskDetail,
    TaskRead,
    TaskStats,
    ToolDescriptor,
)
from app.services.task_service import TaskService
from app.tools.base import tool_registry

router = APIRouter(prefix="/organizations/{organization_id}", tags=["Agent Runtime"])


@router.get("/agents", response_model=DataResponse[list[AgentDescriptor]], summary="List Agents")
async def list_agents(
    tenant: TenantContext = Depends(get_tenant_context),
) -> DataResponse[list[AgentDescriptor]]:
    """Registered agents with their input schema and permitted tools."""
    return DataResponse(data=[AgentDescriptor(**a) for a in agent_registry.describe()])


@router.get("/tools", response_model=DataResponse[list[ToolDescriptor]], summary="List Tools")
async def list_tools(
    tenant: TenantContext = Depends(get_tenant_context),
) -> DataResponse[list[ToolDescriptor]]:
    """Tool registry in Claude tool-definition format."""
    return DataResponse(data=[ToolDescriptor(**t) for t in tool_registry.specs()])


@router.post(
    "/tasks",
    response_model=DataResponse[TaskRead],
    status_code=status.HTTP_201_CREATED,
    summary="Queue Agent Task",
)
async def create_task(
    request: TaskCreate,
    background: BackgroundTasks,
    tenant: TenantContext = Depends(require_roles(*WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[TaskRead]:
    task = await TaskService(session).create(
        tenant.organization_id, tenant.current_user.id, request
    )
    background.add_task(dispatch_pending_tasks)
    return DataResponse(data=TaskRead.model_validate(task))


@router.get("/tasks", response_model=PaginatedResponse[TaskRead], summary="List Agent Tasks")
async def list_tasks(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    order: Literal["asc", "desc"] = Query(default="desc"),
    status_filter: TaskStatus | None = Query(default=None, alias="status"),
    agent_type: str | None = Query(default=None),
    subject_type: str | None = Query(default=None),
    subject_id: str | None = Query(default=None),
    root_only: bool = Query(default=False, description="Hide child tasks"),
    tenant: TenantContext = Depends(get_tenant_context),
    session: AsyncSession = Depends(get_db),
) -> PaginatedResponse[TaskRead]:
    tasks, total = await TaskService(session).list(
        tenant.organization_id,
        PaginationParams(page=page, page_size=page_size),
        SortParams(sort_by="created_at", order=order),
        status=status_filter,
        agent_type=agent_type,
        subject_type=subject_type,
        subject_id=subject_id,
        root_only=root_only,
    )
    return PaginatedResponse(
        data=[TaskRead.model_validate(t) for t in tasks],
        pagination=PaginationMeta.create(page=page, page_size=page_size, total_items=total),
    )


@router.get("/tasks/stats", response_model=DataResponse[TaskStats], summary="Task Status Counts")
async def task_stats(
    tenant: TenantContext = Depends(get_tenant_context),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[TaskStats]:
    counts = await TaskService(session).stats(tenant.organization_id)
    return DataResponse(data=TaskStats(by_status=counts, total=sum(counts.values())))


@router.get("/tasks/{task_id}", response_model=DataResponse[TaskDetail], summary="Get Task Detail")
async def get_task(
    task_id: UUID,
    tenant: TenantContext = Depends(get_tenant_context),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[TaskDetail]:
    """Task with its event history, child tasks and tool calls."""
    return DataResponse(data=await TaskService(session).detail(tenant.organization_id, task_id))


@router.post(
    "/tasks/{task_id}/cancel", response_model=DataResponse[TaskRead], summary="Cancel Task"
)
async def cancel_task(
    task_id: UUID,
    tenant: TenantContext = Depends(require_roles(*WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[TaskRead]:
    task = await TaskService(session).cancel(
        tenant.organization_id, task_id, tenant.current_user.id
    )
    return DataResponse(data=TaskRead.model_validate(task))


@router.post("/tasks/{task_id}/retry", response_model=DataResponse[TaskRead], summary="Retry Task")
async def retry_task(
    task_id: UUID,
    background: BackgroundTasks,
    tenant: TenantContext = Depends(require_roles(*WRITE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[TaskRead]:
    task = await TaskService(session).retry(tenant.organization_id, task_id, tenant.current_user.id)
    background.add_task(dispatch_pending_tasks)
    return DataResponse(data=TaskRead.model_validate(task))
