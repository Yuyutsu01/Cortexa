"""CRM Core Models: leads, their interactions, and the tool-call audit trail."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.domain.enums import Channel, Direction, LeadStatus
from app.models.base import SoftDeleteMixin, TenantAwareEntity
from app.models.types import enum_column


class Lead(TenantAwareEntity, SoftDeleteMixin):
    """A prospective customer moving through the sales funnel."""

    __tablename__ = "leads"
    __table_args__ = (
        Index("ix_leads_org_status", "organization_id", "status"),
        Index("ix_leads_org_email", "organization_id", "email"),
        Index("ix_leads_org_created", "organization_id", "created_at"),
    )

    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    company: Mapped[str | None] = mapped_column(String(150), nullable=True)
    title: Mapped[str | None] = mapped_column(String(150), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    website: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source: Mapped[str | None] = mapped_column(String(50), nullable=True)
    status: Mapped[LeadStatus] = mapped_column(
        enum_column(LeadStatus, "lead_status"), default=LeadStatus.NEW, nullable=False
    )
    score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    score_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    owner_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # Agent-produced knowledge: enrichment, qualification, conversation summary…
    attributes: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    last_contacted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    interactions: Mapped[list["Interaction"]] = relationship(
        "Interaction", back_populates="lead", cascade="all, delete-orphan", lazy="noload"
    )

    def __repr__(self) -> str:
        return f"<Lead(id={self.id}, name={self.full_name!r}, status={self.status})>"


class Interaction(TenantAwareEntity):
    """A touchpoint with a lead: email, call, meeting, chat, note…"""

    __tablename__ = "interactions"
    __table_args__ = (Index("ix_interactions_lead_occurred", "lead_id", "occurred_at"),)

    lead_id: Mapped[UUID] = mapped_column(
        ForeignKey("leads.id", ondelete="CASCADE"), nullable=False, index=True
    )
    channel: Mapped[Channel] = mapped_column(enum_column(Channel, "channel"), nullable=False)
    direction: Mapped[Direction] = mapped_column(
        enum_column(Direction, "direction"), nullable=False
    )
    subject: Mapped[str | None] = mapped_column(String(255), nullable=True)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    author_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    meta: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict, nullable=False)

    lead: Mapped[Lead] = relationship("Lead", back_populates="interactions")


class ToolInvocation(TenantAwareEntity):
    """Audit record of one tool call made by an agent."""

    __tablename__ = "tool_invocations"
    __table_args__ = (Index("ix_tool_invocations_task", "task_id"),)

    task_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("agent_tasks.id", ondelete="CASCADE"), nullable=True
    )
    tool_name: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    arguments: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="success", nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # Set when the call came from an MCP client rather than an agent task.
    mcp_key_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("mcp_access_keys.id", ondelete="SET NULL"), nullable=True, index=True
    )
