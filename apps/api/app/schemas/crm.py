"""CRM Schemas: leads, interactions and deals."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.domain.enums import Channel, DealStage, Direction, LeadStatus


class LeadBase(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=150)
    email: EmailStr | None = None
    company: str | None = Field(default=None, max_length=150)
    title: str | None = Field(default=None, max_length=150)
    phone: str | None = Field(default=None, max_length=50)
    website: str | None = Field(default=None, max_length=255)
    source: str | None = Field(default=None, max_length=50)


class LeadCreate(LeadBase):
    notes: str | None = Field(
        default=None, description="Optional first note, logged as an interaction"
    )
    run_pipeline: bool = Field(default=False, description="Start the AI lead pipeline immediately")


class LeadUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=150)
    email: EmailStr | None = None
    company: str | None = Field(default=None, max_length=150)
    title: str | None = Field(default=None, max_length=150)
    phone: str | None = Field(default=None, max_length=50)
    website: str | None = Field(default=None, max_length=255)
    source: str | None = Field(default=None, max_length=50)
    status: LeadStatus | None = None
    owner_user_id: UUID | None = None


class LeadRead(LeadBase):
    model_config = ConfigDict(from_attributes=True)

    email: str | None = None  # stored values are not re-validated on read
    id: UUID
    organization_id: UUID
    status: LeadStatus
    score: int | None
    score_reason: str | None
    owner_user_id: UUID | None
    attributes: dict[str, Any]
    last_contacted_at: datetime | None
    created_at: datetime
    updated_at: datetime


class InteractionCreate(BaseModel):
    channel: Channel = Channel.NOTE
    direction: Direction = Direction.INTERNAL
    subject: str | None = Field(default=None, max_length=255)
    body: str = Field(..., min_length=1, max_length=20000)
    occurred_at: datetime | None = None
    analyze: bool = Field(
        default=False, description="Queue conversation analysis for inbound interactions"
    )


class InteractionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    lead_id: UUID
    channel: Channel
    direction: Direction
    subject: str | None
    body: str
    occurred_at: datetime
    author_user_id: UUID | None
    external_id: str | None
    meta: dict[str, Any]
    created_at: datetime


class PipelineRequest(BaseModel):
    auto_follow_up: bool = Field(default=True, description="Draft outreach for qualified leads")


class DealBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    lead_id: UUID | None = None
    amount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=14, decimal_places=2)
    currency: str = Field(default="USD", min_length=3, max_length=3)
    stage: DealStage = DealStage.PROSPECTING
    probability: int | None = Field(default=None, ge=0, le=100)
    expected_close_date: date | None = None

    @field_validator("currency")
    @classmethod
    def upper_currency(cls, value: str) -> str:
        return value.upper()


class DealCreate(DealBase):
    pass


class DealUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    amount: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    stage: DealStage | None = None
    probability: int | None = Field(default=None, ge=0, le=100)
    expected_close_date: date | None = None
    lost_reason: str | None = Field(default=None, max_length=2000)


class DealRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    organization_id: UUID
    name: str
    lead_id: UUID | None
    amount: Decimal
    currency: str
    stage: DealStage
    probability: int
    expected_close_date: date | None
    owner_user_id: UUID | None
    closed_at: datetime | None
    lost_reason: str | None
    stage_changed_at: datetime | None
    created_at: datetime
    updated_at: datetime
