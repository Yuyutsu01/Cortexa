"""MCP Access Key and Server Info Schemas."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import McpScope


class McpKeyCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120, description="Where the key is used")
    scope: McpScope = Field(default=McpScope.READ, description="read or write")


class McpKeyRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    scope: McpScope
    key_prefix: str
    created_at: datetime
    last_used_at: datetime | None
    call_count: int
    revoked_at: datetime | None
    is_active: bool


class McpKeyWithSecret(McpKeyRead):
    key: str = Field(..., description="The full key. Returned once, at creation.")


class McpToolInfo(BaseModel):
    name: str
    description: str
    scope: McpScope


class McpServerInfo(BaseModel):
    endpoint: str
    tools: list[McpToolInfo]
    agents: list[str]
