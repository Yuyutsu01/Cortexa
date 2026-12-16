"""MCP Access Key Service: issue, list, revoke and authenticate keys."""

import hashlib
import secrets
from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ResourceNotFoundError
from app.domain.enums import AuditAction
from app.models.mcp import McpAccessKey
from app.schemas.mcp import McpKeyCreate
from app.services.audit_service import AuditService
from app.services.base import BaseService

KEY_PREFIX = "ctx_mcp_"


def generate_key() -> str:
    return KEY_PREFIX + secrets.token_urlsafe(32)


def hash_key(plaintext: str) -> str:
    # Keys carry 256 bits of randomness, so a fast digest is sufficient (no KDF needed).
    return hashlib.sha256(plaintext.encode()).hexdigest()


class McpKeyService(BaseService):
    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session)
        self.audit = AuditService(session)

    async def get(self, organization_id: UUID, key_id: UUID) -> McpAccessKey:
        key = await self.session.scalar(
            select(McpAccessKey).where(
                McpAccessKey.id == key_id, McpAccessKey.organization_id == organization_id
            )
        )
        if key is None:
            raise ResourceNotFoundError("MCP key", key_id)
        return key

    async def list(self, organization_id: UUID) -> Sequence[McpAccessKey]:
        result = await self.session.scalars(
            select(McpAccessKey)
            .where(McpAccessKey.organization_id == organization_id)
            .order_by(McpAccessKey.created_at.desc())
        )
        return result.all()

    async def create(
        self, organization_id: UUID, actor_id: UUID, request: McpKeyCreate
    ) -> tuple[McpAccessKey, str]:
        plaintext = generate_key()
        async with self.transaction():
            key = McpAccessKey(
                organization_id=organization_id,
                name=request.name,
                scope=request.scope,
                key_prefix=plaintext[:12],
                key_hash=hash_key(plaintext),
                created_by_user_id=actor_id,
                call_count=0,
            )
            self.session.add(key)
            await self.session.flush()
            await self.audit.log_event(
                action=AuditAction.MCP_KEY_CREATED,
                resource_type="mcp_key",
                resource_id=str(key.id),
                organization_id=organization_id,
                user_id=actor_id,
                changes={"name": request.name, "scope": request.scope.value},
            )
        return key, plaintext

    async def revoke(self, organization_id: UUID, key_id: UUID, actor_id: UUID) -> McpAccessKey:
        async with self.transaction():
            key = await self.get(organization_id, key_id)
            if key.revoked_at is None:
                key.revoked_at = datetime.now(UTC)
                await self.audit.log_event(
                    action=AuditAction.MCP_KEY_REVOKED,
                    resource_type="mcp_key",
                    resource_id=str(key.id),
                    organization_id=organization_id,
                    user_id=actor_id,
                    changes={"name": key.name},
                )
        return key

    async def authenticate(self, plaintext: str) -> McpAccessKey | None:
        """Return the active key matching ``plaintext``, or None."""
        if not plaintext.startswith(KEY_PREFIX):
            return None
        key = await self.session.scalar(
            select(McpAccessKey).where(McpAccessKey.key_hash == hash_key(plaintext))
        )
        if key is None or key.revoked_at is not None:
            return None
        return key

    async def touch(self, key: McpAccessKey) -> None:
        """Record one use. Committed by the caller's unit of work."""
        key.last_used_at = datetime.now(UTC)
        key.call_count = (key.call_count or 0) + 1
