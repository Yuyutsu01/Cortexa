"""Integration, inbound webhook and outbox schemas."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, computed_field

from app.core.config import get_settings
from app.domain.enums import Channel, IntegrationStatus, IntegrationType, MessageStatus
from app.integrations.adapters import mask_config


class IntegrationCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    type: IntegrationType
    config: dict[str, Any] = Field(default_factory=dict)


class IntegrationUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    status: IntegrationStatus | None = None
    config: dict[str, Any] | None = Field(default=None, description="Merged into existing config")


class IntegrationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    type: IntegrationType
    status: IntegrationStatus
    config: dict[str, Any]
    event_count: int
    last_event_at: datetime | None
    last_error: str | None
    created_at: datetime

    @classmethod
    def from_model(cls, integration: Any) -> "IntegrationRead":
        data = cls.model_validate(integration)
        data.config = mask_config(integration.config)
        return data

    @computed_field  # type: ignore[prop-decorator]
    @property
    def inbound_url(self) -> str | None:
        if self.type != IntegrationType.INBOUND_WEBHOOK:
            return None
        base = get_settings().PUBLIC_API_URL.rstrip("/")
        return f"{base}{get_settings().API_V1_PREFIX}/inbound/{self.id}"


class IntegrationWithSecret(IntegrationRead):
    signing_secret: str = Field(description="Shown on create and rotate only")


class InboundMessage(BaseModel):
    """Payload accepted by the signed inbound webhook."""

    email: EmailStr
    body: str = Field(..., min_length=1, max_length=50000)
    name: str | None = Field(default=None, max_length=150)
    company: str | None = Field(default=None, max_length=150)
    title: str | None = Field(default=None, max_length=150)
    subject: str | None = Field(default=None, max_length=255)
    channel: Channel = Channel.EMAIL
    source: str | None = Field(default=None, max_length=50)
    occurred_at: datetime | None = None
    external_id: str | None = Field(default=None, max_length=200, description="Idempotency key")
    metadata: dict[str, Any] | None = None


class OutboundRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    lead_id: UUID | None
    channel: Channel
    integration_id: UUID | None
    to_address: str | None
    subject: str | None
    body: str
    status: MessageStatus
    purpose: str | None
    created_by_task_id: UUID | None
    approved_by_user_id: UUID | None
    approved_at: datetime | None
    sent_at: datetime | None
    error: str | None
    delivery: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class OutboundUpdate(BaseModel):
    subject: str | None = Field(default=None, max_length=255)
    body: str | None = Field(default=None, min_length=1, max_length=20000)
    to_address: str | None = Field(default=None, max_length=255)
