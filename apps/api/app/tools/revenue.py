"""Revenue Intelligence Tools."""

from typing import Any

from pydantic import BaseModel

from app.services.revenue_service import RevenueService
from app.tools.base import Tool, ToolContext, register_tool


class NoArgs(BaseModel):
    pass


@register_tool
class RevenueSnapshotTool(Tool[NoArgs]):
    name = "revenue_snapshot"
    description = "Current pipeline, forecast, win rate, lead funnel, channel and agent metrics."
    args_model = NoArgs

    async def invoke(self, ctx: ToolContext, args: NoArgs) -> dict[str, Any]:
        return await RevenueService(ctx.session).summary(ctx.organization_id)
