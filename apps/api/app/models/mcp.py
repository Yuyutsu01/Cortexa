"""MCP Access Key Model.

An access key lets an MCP client (Claude Desktop, Claude Code, Cursor…) act inside one
organization. Only a SHA-256 digest of the key is stored; the plaintext is shown once.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.enums import McpScope
from app.models.base import TenantAwareEntity
from app.models.types import enum_column


class McpAccessKey(TenantAwareEntity):
    __tablename__ = "mcp_access_keys"

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    scope: Mapped[McpScope] = mapped_column(
        enum_column(McpScope, "mcp_scope"), default=McpScope.READ, nullable=False
    )
    key_prefix: Mapped[str] = mapped_column(String(16), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    created_by_user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    call_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    @property
    def is_active(self) -> bool:
        return self.revoked_at is None
