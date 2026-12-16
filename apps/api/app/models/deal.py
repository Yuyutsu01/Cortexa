"""Deal Model: revenue opportunities tracked through pipeline stages."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import Date, DateTime, ForeignKey, Index, Integer, Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.enums import DealStage
from app.models.base import SoftDeleteMixin, TenantAwareEntity
from app.models.types import enum_column


class Deal(TenantAwareEntity, SoftDeleteMixin):
    """A sales opportunity with a monetary value and a pipeline stage."""

    __tablename__ = "deals"
    __table_args__ = (Index("ix_deals_org_stage", "organization_id", "stage"),)

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    lead_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("leads.id", ondelete="SET NULL"), nullable=True, index=True
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="USD", nullable=False)
    stage: Mapped[DealStage] = mapped_column(
        enum_column(DealStage, "deal_stage"), default=DealStage.PROSPECTING, nullable=False
    )
    probability: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    expected_close_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    owner_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lost_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    stage_changed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
