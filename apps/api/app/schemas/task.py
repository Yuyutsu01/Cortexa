"""Agent Task Schemas."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.domain.enums import TaskStatus


class TaskCreate(BaseModel):
    """Queue an agent task."""

    agent_type: str = Field(..., min_length=1, max_length=64, description="Registered agent name")
    input: dict[str, Any] = Field(default_factory=dict, description="Agent-specific input")
    priority: int = Field(default=0, ge=-10, le=10, description="Higher runs first")


class TaskEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: str
    from_status: str | None
    to_status: str | None
    message: str
    data: dict[str, Any] | None
    created_at: datetime


class ToolInvocationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tool_name: str
    arguments: dict[str, Any]
    result: dict[str, Any] | None
    status: str
    error: str | None
    duration_ms: int
    created_at: datetime


class TaskRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    agent_type: str
    status: TaskStatus
    priority: int
    input: dict[str, Any]
    output: dict[str, Any] | None
    error: str | None
    attempts: int
    max_attempts: int
    run_after: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
    parent_id: UUID | None
    subject_type: str | None
    subject_id: str | None
    created_by_user_id: UUID | None
    created_at: datetime
    updated_at: datetime


class TaskDetail(TaskRead):
    events: list[TaskEventRead] = Field(default_factory=list)
    children: list[TaskRead] = Field(default_factory=list)
    tool_calls: list[ToolInvocationRead] = Field(default_factory=list)


class AgentDescriptor(BaseModel):
    name: str
    title: str
    description: str
    input_schema: dict[str, Any]
    tools: list[str]
    subject_type: str | None


class ToolDescriptor(BaseModel):
    name: str
    description: str
    input_schema: dict[str, Any]
    mutates: bool


class TaskStats(BaseModel):
    by_status: dict[str, int]
    total: int
