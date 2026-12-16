"""Agent Task Models.

An :class:`AgentTask` is one unit of agent work. It is persisted so execution
survives restarts, can be retried, audited, and observed; :class:`TaskEvent`
records every lifecycle transition and agent log line as an append-only history.
"""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.domain.enums import TaskStatus
from app.models.base import BaseEntity, TenantAwareEntity
from app.models.types import enum_column


class AgentTask(TenantAwareEntity):
    """A persisted, retryable unit of agent work."""

    __tablename__ = "agent_tasks"
    __table_args__ = (
        Index("ix_agent_tasks_claim", "status", "run_after", "priority"),
        Index("ix_agent_tasks_org_created", "organization_id", "created_at"),
        Index("ix_agent_tasks_subject", "organization_id", "subject_type", "subject_id"),
    )

    agent_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[TaskStatus] = mapped_column(
        enum_column(TaskStatus, "task_status"), default=TaskStatus.PENDING, nullable=False
    )
    priority: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    input: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    output: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    # Agent-private scratch state that persists across resumptions (e.g. orchestrator stage).
    state: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    run_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    locked_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    parent_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("agent_tasks.id", ondelete="CASCADE"), nullable=True, index=True
    )
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # Generic link to the domain object the task works on (e.g. "lead", <uuid>).
    subject_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    subject_id: Mapped[str | None] = mapped_column(String(100), nullable=True)

    events: Mapped[list["TaskEvent"]] = relationship(
        "TaskEvent",
        back_populates="task",
        cascade="all, delete-orphan",
        order_by="TaskEvent.created_at",
        lazy="noload",
    )

    def __repr__(self) -> str:
        return f"<AgentTask(id={self.id}, agent={self.agent_type}, status={self.status})>"


class TaskEvent(BaseEntity):
    """Append-only history entry: a status transition or an agent log line."""

    __tablename__ = "agent_task_events"
    __table_args__ = (Index("ix_agent_task_events_task_created", "task_id", "created_at"),)

    task_id: Mapped[UUID] = mapped_column(
        ForeignKey("agent_tasks.id", ondelete="CASCADE"), nullable=False
    )
    organization_id: Mapped[UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Application clock with microseconds: the DB default now() is the *transaction*
    # start on PostgreSQL, so every event written in one transaction would tie.
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default=func.now(),
        nullable=False,
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)  # "transition" | "log"
    from_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    to_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    data: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    task: Mapped[AgentTask] = relationship("AgentTask", back_populates="events")
