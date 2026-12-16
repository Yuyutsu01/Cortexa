"""Channel Integration and Outbound Message Models."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import JSON, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.enums import Channel, IntegrationStatus, IntegrationType, MessageStatus
from app.models.base import TenantAwareEntity
from app.models.types import enum_column


class Integration(TenantAwareEntity):
    """A configured connection to an external channel or system.

    ``config`` holds connector settings (webhook URL, SMTP host…). Values that are
    secrets are never echoed back by the API; ``signing_secret`` authenticates
    inbound webhooks and signs outbound ones.
    """

    __tablename__ = "integrations"
    __table_args__ = (Index("ix_integrations_org_type", "organization_id", "type"),)

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    type: Mapped[IntegrationType] = mapped_column(
        enum_column(IntegrationType, "integration_type"), nullable=False
    )
    status: Mapped[IntegrationStatus] = mapped_column(
        enum_column(IntegrationStatus, "integration_status"),
        default=IntegrationStatus.ACTIVE,
        nullable=False,
    )
    config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    signing_secret: Mapped[str] = mapped_column(String(128), nullable=False)
    event_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_event_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class OutboundMessage(TenantAwareEntity):
    """A message an agent drafted. Nothing is sent until a human approves it."""

    __tablename__ = "outbound_messages"
    __table_args__ = (Index("ix_outbound_messages_org_status", "organization_id", "status"),)

    lead_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("leads.id", ondelete="CASCADE"), nullable=True, index=True
    )
    channel: Mapped[Channel] = mapped_column(enum_column(Channel, "channel"), nullable=False)
    integration_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("integrations.id", ondelete="SET NULL"), nullable=True
    )
    to_address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    subject: Mapped[str | None] = mapped_column(String(255), nullable=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[MessageStatus] = mapped_column(
        enum_column(MessageStatus, "message_status"), default=MessageStatus.DRAFT, nullable=False
    )
    purpose: Mapped[str | None] = mapped_column(String(50), nullable=True)
    created_by_task_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("agent_tasks.id", ondelete="SET NULL"), nullable=True
    )
    approved_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    delivery: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
