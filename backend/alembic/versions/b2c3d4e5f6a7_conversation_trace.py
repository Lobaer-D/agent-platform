"""conversation trace archive

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-12-08 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b2c3d4e5f6a7"
down_revision: Union[str, Sequence[str], None] = "a1b2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "platform_trace_sessions",
        sa.Column("session_id", sa.String(length=64), primary_key=True),
        sa.Column("user_id", sa.String(length=32), nullable=False),
        sa.Column(
            "username_snapshot",
            sa.String(length=64),
            nullable=False,
            server_default=sa.text("''"),
        ),
        sa.Column("agent_id", sa.String(length=255), nullable=False),
        sa.Column(
            "agent_name",
            sa.String(length=255),
            nullable=False,
            server_default=sa.text("''"),
        ),
        sa.Column(
            "workspace_id",
            sa.String(length=128),
            nullable=False,
            server_default=sa.text("''"),
        ),
        sa.Column(
            "name",
            sa.String(length=255),
            nullable=False,
            server_default=sa.text("''"),
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("deleted_at", sa.DateTime(), nullable=False),
        sa.Column("deleted_by", sa.String(length=32), nullable=True),
        sa.Column(
            "deleted_by_username",
            sa.String(length=64),
            nullable=False,
            server_default=sa.text("'system'"),
        ),
        sa.Column(
            "message_count", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "tool_call_count", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "tool_error_count", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "prompt_tokens", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "completion_tokens",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "total_tokens", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column("archived_at", sa.DateTime(), nullable=False),
        sa.Column("retention_until", sa.DateTime(), nullable=True),
    )
    op.create_index(
        "ix_platform_trace_sessions_user_id",
        "platform_trace_sessions",
        ["user_id"],
    )
    op.create_index(
        "ix_platform_trace_sessions_agent_id",
        "platform_trace_sessions",
        ["agent_id"],
    )
    op.create_index(
        "ix_platform_trace_sessions_created_at",
        "platform_trace_sessions",
        ["created_at"],
    )
    op.create_index(
        "ix_platform_trace_sessions_deleted_at",
        "platform_trace_sessions",
        ["deleted_at"],
    )
    op.create_index(
        "ix_platform_trace_sessions_archived_at",
        "platform_trace_sessions",
        ["archived_at"],
    )
    op.create_index(
        "ix_platform_trace_sessions_retention_until",
        "platform_trace_sessions",
        ["retention_until"],
    )

    op.create_table(
        "platform_trace_messages",
        sa.Column("session_id", sa.String(length=64), primary_key=True),
        sa.Column("msg_id", sa.String(length=64), primary_key=True),
        sa.Column(
            "role",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("''"),
        ),
        sa.Column(
            "name",
            sa.String(length=255),
            nullable=False,
            server_default=sa.text("''"),
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("archived_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_platform_trace_messages_session_created",
        "platform_trace_messages",
        ["session_id", "created_at"],
    )

    op.add_column(
        "platform_audit_logs",
        sa.Column("session_id", sa.String(length=64), nullable=True),
    )
    op.create_index(
        "ix_platform_audit_logs_session_id",
        "platform_audit_logs",
        ["session_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_platform_audit_logs_session_id",
        table_name="platform_audit_logs",
    )
    op.drop_column("platform_audit_logs", "session_id")
    op.drop_index(
        "ix_platform_trace_messages_session_created",
        table_name="platform_trace_messages",
    )
    op.drop_table("platform_trace_messages")
    op.drop_index(
        "ix_platform_trace_sessions_retention_until",
        table_name="platform_trace_sessions",
    )
    op.drop_index(
        "ix_platform_trace_sessions_archived_at",
        table_name="platform_trace_sessions",
    )
    op.drop_index(
        "ix_platform_trace_sessions_deleted_at",
        table_name="platform_trace_sessions",
    )
    op.drop_index(
        "ix_platform_trace_sessions_created_at",
        table_name="platform_trace_sessions",
    )
    op.drop_index(
        "ix_platform_trace_sessions_agent_id",
        table_name="platform_trace_sessions",
    )
    op.drop_index(
        "ix_platform_trace_sessions_user_id",
        table_name="platform_trace_sessions",
    )
    op.drop_table("platform_trace_sessions")
