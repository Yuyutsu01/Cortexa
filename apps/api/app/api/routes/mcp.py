"""MCP Access Routes: manage the keys MCP clients use to connect to Cortexa."""

from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import MANAGE_ROLES, TenantContext, get_db, get_tenant_context, require_roles
from app.core.config import Settings, get_settings
from app.mcp import catalog
from app.models.mcp import McpAccessKey
from app.schemas.common import DataResponse
from app.schemas.mcp import (
    McpKeyCreate,
    McpKeyRead,
    McpKeyWithSecret,
    McpServerInfo,
    McpToolInfo,
)
from app.services.mcp_key_service import McpKeyService

router = APIRouter(prefix="/organizations/{organization_id}/mcp", tags=["MCP Access"])


def _read(key: McpAccessKey) -> McpKeyRead:
    return McpKeyRead.model_validate(key)


@router.get("/keys", response_model=DataResponse[list[McpKeyRead]], summary="List MCP Keys")
async def list_keys(
    tenant: TenantContext = Depends(get_tenant_context),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[list[McpKeyRead]]:
    items = await McpKeyService(session).list(tenant.organization_id)
    return DataResponse(data=[_read(k) for k in items])


@router.post(
    "/keys",
    response_model=DataResponse[McpKeyWithSecret],
    status_code=status.HTTP_201_CREATED,
    summary="Create MCP Key",
)
async def create_key(
    request: McpKeyCreate,
    tenant: TenantContext = Depends(require_roles(*MANAGE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[McpKeyWithSecret]:
    """The full key is returned only here; Cortexa stores a hash of it."""
    key, plaintext = await McpKeyService(session).create(
        tenant.organization_id, tenant.current_user.id, request
    )
    return DataResponse(data=McpKeyWithSecret(**_read(key).model_dump(), key=plaintext))


@router.post(
    "/keys/{key_id}/revoke", response_model=DataResponse[McpKeyRead], summary="Revoke MCP Key"
)
async def revoke_key(
    key_id: UUID,
    tenant: TenantContext = Depends(require_roles(*MANAGE_ROLES)),
    session: AsyncSession = Depends(get_db),
) -> DataResponse[McpKeyRead]:
    key = await McpKeyService(session).revoke(
        tenant.organization_id, key_id, tenant.current_user.id
    )
    return DataResponse(data=_read(key))


@router.get("/info", response_model=DataResponse[McpServerInfo], summary="MCP Server Info")
async def server_info(
    tenant: TenantContext = Depends(get_tenant_context),
    settings: Settings = Depends(get_settings),
) -> DataResponse[McpServerInfo]:
    """Where MCP clients connect, and which tools each key scope unlocks."""
    return DataResponse(
        data=McpServerInfo(
            endpoint=f"{settings.PUBLIC_API_URL.rstrip('/')}/mcp",
            tools=[
                McpToolInfo(name=name, description=description, scope=scope)
                for name, description, scope, _ in catalog.describe()
            ],
            agents=catalog.startable_agents(),
        )
    )
