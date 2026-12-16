"""Messaging Tools.

Agents can *draft* outbound messages but never send them: every draft lands in the
outbox in DRAFT status and requires human approval before delivery.
"""

from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.domain.enums import Channel, MessageStatus
from app.models.integration import OutboundMessage
from app.repositories.base import TenantRepository
from app.tools.base import Tool, ToolContext, ToolError, register_tool
from app.tools.crm import load_lead


class DraftMessageArgs(BaseModel):
    lead_id: UUID
    channel: Channel = Channel.EMAIL
    subject: str | None = Field(default=None, max_length=255)
    body: str = Field(..., min_length=1, max_length=20000)
    purpose: str = Field(default="follow_up", max_length=50)


@register_tool
class DraftMessageTool(Tool[DraftMessageArgs]):
    name = "draft_message"
    description = "Save an outbound message to the outbox as a draft awaiting human approval."
    args_model = DraftMessageArgs
    mutates = True

    async def invoke(self, ctx: ToolContext, args: DraftMessageArgs) -> dict[str, Any]:
        lead = await load_lead(ctx, args.lead_id)
        if args.channel == Channel.EMAIL and not lead.email:
            raise ToolError("Lead has no email address", "NO_RECIPIENT")
        message = OutboundMessage(
            lead_id=lead.id,
            channel=args.channel,
            to_address=lead.email if args.channel == Channel.EMAIL else None,
            subject=args.subject,
            body=args.body,
            purpose=args.purpose,
            status=MessageStatus.DRAFT,
            created_by_task_id=ctx.task_id,
        )
        await TenantRepository(OutboundMessage, ctx.session).create(ctx.organization_id, message)
        return {
            "message_id": str(message.id),
            "status": MessageStatus.DRAFT.value,
            "to": message.to_address,
            "subject": message.subject,
        }
