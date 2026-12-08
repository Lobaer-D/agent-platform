from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    # Columns are TIMESTAMP WITHOUT TIME ZONE; asyncpg rejects aware
    # datetimes against them. Store naive UTC consistently.
    return datetime.now(timezone.utc).replace(tzinfo=None)


class PlatformBase(DeclarativeBase):
    pass


class User(PlatformBase):
    __tablename__ = "platform_users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    display_name: Mapped[str] = mapped_column(String(64), default="")
    role: Mapped[str] = mapped_column(String(16), default="user")
    status: Mapped[str] = mapped_column(String(16), default="active")
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )


class AgentAssignment(PlatformBase):
    __tablename__ = "platform_agent_assignments"
    __table_args__ = (
        UniqueConstraint("user_id", "owner_id", "agent_id", name="uq_assignment"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("platform_users.id"), index=True
    )
    owner_id: Mapped[str] = mapped_column(String(255))
    agent_id: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AgentSettings(PlatformBase):
    __tablename__ = "platform_agent_settings"

    owner_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    agent_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    chat_model_config: Mapped[dict] = mapped_column(JSON, default=dict)
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )


class PlatformSpace(PlatformBase):
    """A user-owned space for one agent.

    ``id`` doubles as the AgentScope ``workspace_id``, so the space's
    files live under ``workspace_dir/<id>``.
    """

    __tablename__ = "platform_spaces"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(255), index=True)
    agent_id: Mapped[str] = mapped_column(String(255), index=True)
    name: Mapped[str] = mapped_column(String(128), default="")
    auto_created: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )


class SandboxAssignment(PlatformBase):
    """Last known placement/state of one workspace's sandbox.

    AgentScope stores ``workspace_id`` on the session record, but that is
    only the binding. This table adds the operational state needed by
    reapers, dashboards and multi-replica coordination: the sandbox id,
    the image it was created from, when it was last used and when it is
    expected to expire. It is a cache of runtime state, never the source
    of truth for ownership.
    """

    __tablename__ = "platform_sandbox_assignments"

    workspace_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(32), index=True)
    agent_id: Mapped[str] = mapped_column(String(255), index=True)
    session_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
    sandbox_id: Mapped[str | None] = mapped_column(
        String(128), nullable=True, index=True
    )
    image: Mapped[str] = mapped_column(String(255), default="")
    image_digest: Mapped[str] = mapped_column(String(64), default="")
    # cold / creating / running / paused / failed / deleted
    state: Mapped[str] = mapped_column(String(16), default="cold", index=True)
    last_active_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, index=True
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    cleanup_due_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )


class MarketMCP(PlatformBase):
    """A reusable MCP configuration published to the admin MCP market.

    Market entries are installed once and then bound to any number of
    agents; they are not attached to an agent themselves.
    """

    __tablename__ = "platform_market_mcps"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    description: Mapped[str] = mapped_column(String(1024), default="")
    # Serialized ``MCPClient`` (name + mcp_config + ...).
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    # ``manual`` or ``hub``.
    source: Mapped[str] = mapped_column(String(16), default="manual")
    hub_id: Mapped[str] = mapped_column(String(64), default="")
    card_id: Mapped[str] = mapped_column(String(255), default="")
    version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )


class MarketSkill(PlatformBase):
    """A reusable skill archive published to the admin skill market.

    The archive lives under ``data_dir/market-skills``; binding an agent
    copies it into that agent's preset so deleting the market entry does
    not break existing agents.
    """

    __tablename__ = "platform_market_skills"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    description: Mapped[str] = mapped_column(String(1024), default="")
    # Path relative to ``Settings.data_dir``.
    archive_path: Mapped[str] = mapped_column(String(512), default="")
    fmt: Mapped[str] = mapped_column(String(16), default="zip")
    # ``upload`` or ``hub``.
    source: Mapped[str] = mapped_column(String(16), default="upload")
    hub_id: Mapped[str] = mapped_column(String(64), default="")
    card_id: Mapped[str] = mapped_column(String(255), default="")
    version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )


class AuditLog(PlatformBase):
    __tablename__ = "platform_audit_logs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    username_snapshot: Mapped[str] = mapped_column(String(64), default="")
    action: Mapped[str] = mapped_column(String(64), index=True)
    resource_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    resource_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    session_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class TraceSession(PlatformBase):
    """Snapshot of a session archived just before deletion."""

    __tablename__ = "platform_trace_sessions"

    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(32), index=True)
    username_snapshot: Mapped[str] = mapped_column(String(64), default="")
    agent_id: Mapped[str] = mapped_column(String(255), index=True)
    agent_name: Mapped[str] = mapped_column(String(255), default="")
    workspace_id: Mapped[str] = mapped_column(String(128), default="")
    name: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime)
    deleted_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    deleted_by: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )
    deleted_by_username: Mapped[str] = mapped_column(
        String(64), default="system"
    )
    message_count: Mapped[int] = mapped_column(Integer, default=0)
    tool_call_count: Mapped[int] = mapped_column(Integer, default=0)
    tool_error_count: Mapped[int] = mapped_column(Integer, default=0)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0)
    archived_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, index=True
    )
    retention_until: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, index=True
    )


class TraceMessage(PlatformBase):
    """Snapshot of one message belonging to an archived session."""

    __tablename__ = "platform_trace_messages"
    __table_args__ = (
        Index(
            "ix_platform_trace_messages_session_created",
            "session_id",
            "created_at",
        ),
    )

    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    msg_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    role: Mapped[str] = mapped_column(String(16), default="")
    name: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime)
    payload: Mapped[dict] = mapped_column(JSON)
    archived_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow
    )
