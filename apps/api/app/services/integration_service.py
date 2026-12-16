"""Integration & Outbox Services.

Inbound: a signed webhook delivers a message from any channel; it is matched to (or
creates) a lead, recorded as an interaction, analysed by the conversation agent and,
for new leads, run through the lead pipeline. ``external_id`` makes delivery idempotent.

Outbound: agents draft messages; a person approves, which queues delivery.
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import CortexaException, DomainRuleError, ResourceNotFoundError
from app.domain.enums import (
    AuditAction,
    Channel,
    Direction,
    IntegrationStatus,
    IntegrationType,
    LeadStatus,
    MessageStatus,
)
from app.integrations.adapters import REQUIRED_CONFIG
from app.integrations.signing import SignatureError, generate_secret, verify
from app.models.agent_task import AgentTask
from app.models.crm import Interaction, Lead
from app.models.integration import Integration, OutboundMessage
from app.repositories.base import TenantRepository
from app.repositories.crm_repository import InteractionRepository, LeadRepository
from app.schemas.common import PaginationParams, SortParams
from app.schemas.integration import (
    InboundMessage,
    IntegrationCreate,
    IntegrationUpdate,
    OutboundUpdate,
)
from app.services.audit_service import AuditService
from app.services.base import BaseService
from app.services.task_service import TaskService


class InvalidSignatureError(CortexaException):
    def __init__(self, reason: str) -> None:
        super().__init__(
            message=f"Invalid webhook signature: {reason}",
            code="INVALID_SIGNATURE",
            status_code=401,
        )


class IntegrationService(BaseService):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session)
        self.repo = TenantRepository(Integration, session)
        self.audit = AuditService(session)
        self.tasks = TaskService(session)

    @staticmethod
    def _validate_config(kind: IntegrationType, config: dict[str, Any]) -> None:
        missing = [k for k in REQUIRED_CONFIG.get(kind, ()) if not config.get(k)]
        if missing:
            raise DomainRuleError(
                f"{kind.value} integration requires config: {', '.join(missing)}",
                code="INVALID_CONFIG",
            )

    async def get(self, organization_id: UUID, integration_id: UUID) -> Integration:
        integration = await self.repo.get_by_id(organization_id, integration_id)
        if integration is None:
            raise ResourceNotFoundError("Integration", integration_id)
        return integration

    async def list(self, organization_id: UUID) -> Sequence[Integration]:
        items, _ = await self.repo.list(
            organization_id,
            PaginationParams(page=1, page_size=100),
            SortParams(sort_by="created_at", order="asc"),
        )
        return items

    async def create(
        self, organization_id: UUID, actor_id: UUID, request: IntegrationCreate
    ) -> Integration:
        self._validate_config(request.type, request.config)
        async with self.transaction():
            integration = Integration(
                name=request.name,
                type=request.type,
                status=IntegrationStatus.ACTIVE,
                config=request.config,
                signing_secret=generate_secret(),
            )
            await self.repo.create(organization_id, integration)
            await self.audit.log_event(
                action=AuditAction.INTEGRATION_CREATED,
                resource_type="integration",
                resource_id=str(integration.id),
                organization_id=organization_id,
                user_id=actor_id,
                changes={"name": request.name, "type": request.type.value},
            )
        return integration

    async def update(
        self,
        organization_id: UUID,
        integration_id: UUID,
        actor_id: UUID,
        request: IntegrationUpdate,
    ) -> Integration:
        async with self.transaction():
            integration = await self.get(organization_id, integration_id)
            if request.name is not None:
                integration.name = request.name
            if request.status is not None:
                integration.status = request.status
            if request.config is not None:
                merged = {**integration.config, **request.config}
                self._validate_config(IntegrationType(integration.type), merged)
                integration.config = merged
            await self.repo.update(organization_id, integration)
            await self.audit.log_event(
                action=AuditAction.INTEGRATION_UPDATED,
                resource_type="integration",
                resource_id=str(integration.id),
                organization_id=organization_id,
                user_id=actor_id,
                changes={"fields": sorted(request.model_dump(exclude_unset=True))},
            )
        return integration

    async def rotate_secret(
        self, organization_id: UUID, integration_id: UUID, actor_id: UUID
    ) -> Integration:
        async with self.transaction():
            integration = await self.get(organization_id, integration_id)
            integration.signing_secret = generate_secret()
            await self.repo.update(organization_id, integration)
            await self.audit.log_event(
                action=AuditAction.INTEGRATION_SECRET_ROTATED,
                resource_type="integration",
                resource_id=str(integration.id),
                organization_id=organization_id,
                user_id=actor_id,
            )
        return integration

    async def delete(self, organization_id: UUID, integration_id: UUID, actor_id: UUID) -> None:
        async with self.transaction():
            integration = await self.get(organization_id, integration_id)
            await self.repo.delete(organization_id, integration)
            await self.audit.log_event(
                action=AuditAction.INTEGRATION_DELETED,
                resource_type="integration",
                resource_id=str(integration_id),
                organization_id=organization_id,
            )

    # ------------------------------------------------------------------ inbound

    async def authenticate_inbound(
        self, integration_id: UUID, body: bytes, timestamp: str | None, signature: str | None
    ) -> Integration:
        """Find the integration and verify the request signature (no tenant context yet)."""
        integration = await self.session.get(Integration, integration_id)
        # Same error for unknown, disabled, wrong type and bad signature: no oracle.
        if (
            integration is None
            or integration.status != IntegrationStatus.ACTIVE
            or integration.type != IntegrationType.INBOUND_WEBHOOK
        ):
            raise InvalidSignatureError("unknown or inactive integration")
        try:
            verify(
                integration.signing_secret,
                body,
                timestamp,
                signature,
                tolerance_seconds=get_settings().INBOUND_SIGNATURE_TOLERANCE_SECONDS,
            )
        except SignatureError as exc:
            raise InvalidSignatureError(str(exc)) from exc
        return integration

    async def receive(self, integration: Integration, message: InboundMessage) -> dict[str, Any]:
        org_id = integration.organization_id
        leads = LeadRepository(self.session)
        interactions = InteractionRepository(self.session)
        async with self.transaction():
            if message.external_id:
                existing = await interactions.find_external(
                    org_id, f"{integration.id}:{message.external_id}"
                )
                if existing is not None:
                    return {
                        "duplicate": True,
                        "lead_id": str(existing.lead_id),
                        "interaction_id": str(existing.id),
                    }

            lead = await leads.get_by_email(org_id, message.email)
            created = lead is None
            if lead is None:
                lead = Lead(
                    full_name=message.name or message.email.split("@")[0],
                    email=message.email.lower(),
                    company=message.company,
                    title=message.title,
                    source=message.source or f"inbound:{Channel(message.channel).value}",
                    status=LeadStatus.NEW,
                    attributes={},
                )
                await leads.create(org_id, lead)
            item = Interaction(
                lead_id=lead.id,
                channel=message.channel,
                direction=Direction.INBOUND,
                subject=message.subject,
                body=message.body,
                occurred_at=message.occurred_at or datetime.now(UTC),
                external_id=f"{integration.id}:{message.external_id}"
                if message.external_id
                else None,
                meta={"integration_id": str(integration.id), **(message.metadata or {})},
            )
            await interactions.create(org_id, item)
            integration.event_count += 1
            integration.last_event_at = datetime.now(UTC)

            queued: list[AgentTask] = [
                await self.tasks.enqueue(
                    org_id,
                    None,
                    "conversation_analysis",
                    {"lead_id": str(lead.id), "interaction_id": str(item.id)},
                    subject_type="lead",
                    subject_id=str(lead.id),
                    audit=False,
                )
            ]
            if created:
                queued.append(
                    await self.tasks.enqueue(
                        org_id,
                        None,
                        "lead_pipeline",
                        {"lead_id": str(lead.id), "auto_follow_up": True},
                        subject_type="lead",
                        subject_id=str(lead.id),
                        audit=False,
                    )
                )
        return {
            "duplicate": False,
            "lead_id": str(lead.id),
            "lead_created": created,
            "interaction_id": str(item.id),
            "task_ids": [str(t.id) for t in queued],
        }


class OutboxService(BaseService):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session)
        self.repo = TenantRepository(OutboundMessage, session)
        self.audit = AuditService(session)
        self.tasks = TaskService(session)

    async def get(self, organization_id: UUID, message_id: UUID) -> OutboundMessage:
        message = await self.repo.get_by_id(organization_id, message_id)
        if message is None:
            raise ResourceNotFoundError("Message", message_id)
        return message

    async def list(
        self,
        organization_id: UUID,
        pagination: PaginationParams,
        status: MessageStatus | None = None,
        lead_id: UUID | None = None,
    ) -> tuple[Sequence[OutboundMessage], int]:
        from sqlalchemy import func

        query = select(OutboundMessage).where(OutboundMessage.organization_id == organization_id)
        if status is not None:
            query = query.where(OutboundMessage.status == status)
        if lead_id is not None:
            query = query.where(OutboundMessage.lead_id == lead_id)
        total = (
            await self.session.execute(select(func.count()).select_from(query.subquery()))
        ).scalar_one()
        query = (
            query.order_by(OutboundMessage.created_at.desc())
            .offset(pagination.offset)
            .limit(pagination.limit)
        )
        return (await self.session.execute(query)).scalars().all(), total

    async def edit(
        self, organization_id: UUID, message_id: UUID, request: OutboundUpdate
    ) -> OutboundMessage:
        async with self.transaction():
            message = await self.get(organization_id, message_id)
            if message.status != MessageStatus.DRAFT:
                raise DomainRuleError("Only drafts can be edited", code="MESSAGE_NOT_DRAFT")
            for key, value in request.model_dump(exclude_unset=True).items():
                setattr(message, key, value)
            await self.repo.update(organization_id, message)
        return message

    async def approve(
        self, organization_id: UUID, message_id: UUID, actor_id: UUID
    ) -> tuple[OutboundMessage, AgentTask]:
        async with self.transaction():
            message = await self.get(organization_id, message_id)
            if message.status not in (MessageStatus.DRAFT, MessageStatus.FAILED):
                raise DomainRuleError(
                    f"Message is {MessageStatus(message.status).value}; only drafts or failed messages can be sent",
                    code="MESSAGE_NOT_SENDABLE",
                )
            message.status = MessageStatus.APPROVED
            message.approved_by_user_id = actor_id
            message.approved_at = datetime.now(UTC)
            message.error = None
            task = await self.tasks.enqueue(
                organization_id,
                actor_id,
                "message_delivery",
                {"message_id": str(message.id)},
                subject_type="lead" if message.lead_id else None,
                subject_id=str(message.lead_id) if message.lead_id else None,
                audit=False,
            )
            await self.audit.log_event(
                action=AuditAction.MESSAGE_APPROVED,
                resource_type="outbound_message",
                resource_id=str(message.id),
                organization_id=organization_id,
                user_id=actor_id,
                changes={"task_id": str(task.id)},
            )
        return message, task

    async def discard(
        self, organization_id: UUID, message_id: UUID, actor_id: UUID
    ) -> OutboundMessage:
        async with self.transaction():
            message = await self.get(organization_id, message_id)
            if message.status not in (MessageStatus.DRAFT, MessageStatus.FAILED):
                raise DomainRuleError(
                    "Only drafts or failed messages can be discarded", code="MESSAGE_NOT_DRAFT"
                )
            message.status = MessageStatus.DISCARDED
            await self.audit.log_event(
                action=AuditAction.MESSAGE_DISCARDED,
                resource_type="outbound_message",
                resource_id=str(message.id),
                organization_id=organization_id,
                user_id=actor_id,
            )
        return message
