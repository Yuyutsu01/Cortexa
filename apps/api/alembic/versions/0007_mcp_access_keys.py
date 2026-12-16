"""Iteration 8: MCP access keys, and tool calls attributed to them.

Revision ID: 0007_mcp_access_keys
Revises: 0006_integrations_revenue
Create Date: 2026-12-16 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_mcp_access_keys"
down_revision: str | None = "0006_integrations_revenue"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "mcp_access_keys",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("organization_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("scope", sa.String(length=32), nullable=False),
        sa.Column("key_prefix", sa.String(length=16), nullable=False),
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("call_count", sa.Integer(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_mcp_access_keys_id"), "mcp_access_keys", ["id"])
    op.create_index(
        op.f("ix_mcp_access_keys_organization_id"), "mcp_access_keys", ["organization_id"]
    )
    op.create_index(
        op.f("ix_mcp_access_keys_key_hash"), "mcp_access_keys", ["key_hash"], unique=True
    )

    op.add_column("tool_invocations", sa.Column("mcp_key_id", sa.Uuid(), nullable=True))
    op.create_index(op.f("ix_tool_invocations_mcp_key_id"), "tool_invocations", ["mcp_key_id"])
    op.create_foreign_key(
        "fk_tool_invocations_mcp_key_id",
        "tool_invocations",
        "mcp_access_keys",
        ["mcp_key_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_tool_invocations_mcp_key_id", "tool_invocations", type_="foreignkey")
    op.drop_index(op.f("ix_tool_invocations_mcp_key_id"), table_name="tool_invocations")
    op.drop_column("tool_invocations", "mcp_key_id")
    op.drop_table("mcp_access_keys")
