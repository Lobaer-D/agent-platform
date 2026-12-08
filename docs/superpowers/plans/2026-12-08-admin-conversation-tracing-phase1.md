# 管理端对话追踪 Phase 1 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让管理员在管理端查看用户的在线与已删除会话的完整对话、工具调用、耗时、失败与 token 统计，并在删除时归档、按保留期清理。

**Architecture:** 在线会话直接读取 AgentScope 的 `sessions` / `messages`；`ArchivingStorage` 在删除会话或单条消息前把快照写入平台自己的 `platform_trace_*` 表；`TraceService` 合并在线与归档数据，`/api/admin/traces` 暴露给管理端；后台任务按保留期清理归档。Phase 1 不包含平台操作时间线和 Langfuse。

**Tech Stack:** Python 3.11、FastAPI、SQLAlchemy 2 async、Alembic、AgentScope 2.0.12、Pytest、React 19、Ant Design 5、TypeScript、Vite。

## Global Constraints

- 后端 Python `>=3.11`，AgentScope `>=2.0.12,<2.1`（来自 `backend/pyproject.toml`）。
- 所有平台时间戳使用 naive UTC（复用 `agent_platform.db.models.utcnow`）。
- 所有 `/api/admin/traces` 接口仅管理员可访问，复用 `security.auth.require_admin`。
- 在线会话不复制消息；只在删除前归档。
- 归档写入失败时必须中止删除（fail closed），不能静默丢数据。
- 归档保留期默认 `90` 天，`0` 表示永久；只清理归档，不清现在线会话。
- 新配置项必须以大写环境变量形式同步到根目录 `.env.example`、`backend/.env.example` 和 `docker-compose.yml` 的 backend 环境。
- 前端只使用 `admin-web` 现有依赖（antd、axios、dayjs、react-router-dom），不新增 npm 包。
- Langfuse 必须由 `LANGFUSE_ENABLED` 环境变量控制，默认 `false`；关闭时不初始化 exporter、不挂载追踪中间件。该要求由 Phase 3 实现，Phase 1 不依赖 Langfuse。

---

## File Structure

**Backend**

- Modify: `backend/src/agent_platform/db/models.py` — 归档表模型、`AuditLog.session_id`。
- Create: `backend/alembic/versions/b2c3d4e5f6a7_conversation_trace.py` — 归档表与审计列迁移。
- Create: `backend/src/agent_platform/trace/__init__.py` — 空包标记。
- Create: `backend/src/agent_platform/trace/stats.py` — 从消息 JSON 提取统计。
- Create: `backend/src/agent_platform/trace/archive.py` — 归档表读写与保留期清理。
- Create: `backend/src/agent_platform/trace/storage.py` — `ArchivingStorage` 与删除操作者上下文。
- Create: `backend/src/agent_platform/trace/retention.py` — 后台清理任务。
- Create: `backend/src/agent_platform/trace/service.py` — 在线/归档查询合并与 summary。
- Create: `backend/src/agent_platform/trace/api.py` — `/api/admin/traces` 路由。
- Modify: `backend/src/agent_platform/app/config.py` — 保留期配置。
- Modify: `backend/src/agent_platform/app/runtime.py` — 装配归档 storage、service、路由、清理任务。
- Modify: `backend/src/agent_platform/api/middleware.py` — 删除操作者上下文。
- Modify: `backend/alembic/versions/...`（见上）与 `backend/tests/test_migrations.py`。
- Test: `backend/tests/test_trace_models.py`
- Test: `backend/tests/test_trace_stats.py`
- Test: `backend/tests/test_trace_archive.py`
- Test: `backend/tests/test_trace_storage.py`
- Test: `backend/tests/test_trace_service.py`
- Test: `backend/tests/test_trace_api.py`

**Frontend**

- Create: `admin-web/src/api/traces.ts` — 类型与请求函数。
- Create: `admin-web/src/components/trace/ToolCallCard.tsx` — 工具调用卡片。
- Create: `admin-web/src/components/trace/MessageTimeline.tsx` — 对话时间线。
- Create: `admin-web/src/pages/TracesPage.tsx` — 管理端页面。
- Modify: `admin-web/src/App.tsx` — 路由。
- Modify: `admin-web/src/layouts/AdminLayout.tsx` — 导航。

---

### Task 1: 归档数据模型与迁移

**Files:**
- Modify: `backend/src/agent_platform/db/models.py`
- Create: `backend/alembic/versions/b2c3d4e5f6a7_conversation_trace.py`
- Modify: `backend/tests/test_migrations.py`
- Test: `backend/tests/test_trace_models.py`

**Interfaces:**
- Consumes: `PlatformBase`, `utcnow` from `agent_platform.db.models`.
- Produces: ORM 类 `TraceSession`、`TraceMessage`；`AuditLog.session_id: str | None` 列；表 `platform_trace_sessions`、`platform_trace_messages`。

- [ ] **Step 1: 写失败测试**

Create `backend/tests/test_trace_models.py`:

```python
from agent_platform.db.models import PlatformBase


def test_trace_tables_and_audit_session_column():
    tables = PlatformBase.metadata.tables

    assert "platform_trace_sessions" in tables
    assert "platform_trace_messages" in tables
    assert "session_id" in tables["platform_audit_logs"].columns


def test_trace_session_columns():
    columns = set(
        PlatformBase.metadata.tables["platform_trace_sessions"].columns.keys()
    )

    assert {
        "session_id",
        "user_id",
        "username_snapshot",
        "agent_id",
        "agent_name",
        "workspace_id",
        "name",
        "created_at",
        "updated_at",
        "deleted_at",
        "deleted_by",
        "deleted_by_username",
        "message_count",
        "tool_call_count",
        "tool_error_count",
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "archived_at",
        "retention_until",
    } <= columns
```

Modify `backend/tests/test_migrations.py` expected table set:

```python
    assert {
        "platform_users",
        "platform_agent_assignments",
        "platform_agent_settings",
        "platform_audit_logs",
        "platform_spaces",
        "platform_trace_sessions",
        "platform_trace_messages",
    } <= tables
```

Also append after the table assertion:

```python
    audit_columns = {
        column["name"] for column in inspect(engine).get_columns("platform_audit_logs")
    }
    assert "session_id" in audit_columns
```

- [ ] **Step 2: 运行测试确认失败**

Run:

```bash
cd backend
.venv/Scripts/python.exe -m pytest tests/test_trace_models.py tests/test_migrations.py -v
```

Expected: `test_trace_models.py` FAIL（缺少表/列），`test_migrations.py` FAIL（迁移后表不存在）。

- [ ] **Step 3: 修改模型**

In `backend/src/agent_platform/db/models.py`, update imports:

```python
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
```

Add `session_id` to `AuditLog` before `ip`:

```python
    detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    session_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
```

Append at the end of the file:

```python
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
```

- [ ] **Step 4: 写 Alembic 迁移**

Create `backend/alembic/versions/b2c3d4e5f6a7_conversation_trace.py`:

```python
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
```

Create empty package marker `backend/src/agent_platform/trace/__init__.py`:

```python
"""Conversation tracing and archive support."""
```

- [ ] **Step 5: 运行测试确认通过**

Run:

```bash
cd backend
.venv/Scripts/python.exe -m pytest tests/test_trace_models.py tests/test_migrations.py -v
```

Expected: PASS。

- [ ] **Step 6: 提交**

```bash
git add backend/src/agent_platform/db/models.py \
  backend/alembic/versions/b2c3d4e5f6a7_conversation_trace.py \
  backend/src/agent_platform/trace/__init__.py \
  backend/tests/test_trace_models.py \
  backend/tests/test_migrations.py
git commit -m "feat(trace): add archive tables and audit session column"
```

---

### Task 2: 消息统计提取

**Files:**
- Create: `backend/src/agent_platform/trace/stats.py`
- Test: `backend/tests/test_trace_stats.py`

**Interfaces:**
- Produces:
  - `parse_timestamp(value: Any) -> datetime | None`
  - `MessageStats` with `message_count`, `tool_call_count`, `tool_error_count`, `prompt_tokens`, `completion_tokens`, `first_at`, `last_at`, `tools: dict[str, ToolStat]`, property `total_tokens`, method `to_dict()`.
  - `summarize(payloads: Iterable[dict]) -> MessageStats`

- [ ] **Step 1: 写失败测试**

Create `backend/tests/test_trace_stats.py`:

```python
from agent_platform.trace.stats import parse_timestamp, summarize


def _payload(
    msg_id: str,
    role: str,
    *,
    content=None,
    created_at="2026-12-08T10:00:00",
    finished_at=None,
    usage=None,
):
    return {
        "id": msg_id,
        "role": role,
        "name": "tester",
        "content": content or [],
        "created_at": created_at,
        "finished_at": finished_at,
        "usage": usage,
    }


def test_summarize_counts_tools_tokens_and_failures():
    payloads = [
        _payload(
            "m1",
            "user",
            content=[{"type": "text", "text": "hi"}],
        ),
        _payload(
            "m2",
            "assistant",
            created_at="2026-12-08T10:00:01",
            finished_at="2026-12-08T10:00:03",
            usage={"input_tokens": 100, "output_tokens": 20},
            content=[
                {
                    "type": "tool_call",
                    "id": "c1",
                    "name": "Bash",
                    "input": "{}",
                    "state": "finished",
                    "created_at": "2026-12-08T10:00:01",
                    "finished_at": "2026-12-08T10:00:02.500000",
                },
                {
                    "type": "tool_result",
                    "id": "c1",
                    "name": "Bash",
                    "state": "error",
                    "output": "boom",
                    "created_at": "2026-12-08T10:00:02.500000",
                    "finished_at": "2026-12-08T10:00:02.800000",
                },
            ],
        ),
    ]

    stats = summarize(payloads)

    assert stats.message_count == 2
    assert stats.tool_call_count == 1
    assert stats.tool_error_count == 1
    assert stats.prompt_tokens == 100
    assert stats.completion_tokens == 20
    assert stats.total_tokens == 120
    assert stats.first_at.isoformat() == "2026-12-08T10:00:00"
    assert stats.last_at.isoformat() == "2026-12-08T10:00:03"

    tool = stats.tools["Bash"]
    assert tool.calls == 1
    assert tool.errors == 1
    assert tool.total_duration_ms == 1500
    assert tool.max_duration_ms == 1500


def test_summarize_ignores_successful_tool_results():
    stats = summarize(
        [
            _payload(
                "m1",
                "assistant",
                content=[
                    {
                        "type": "tool_call",
                        "id": "c1",
                        "name": "Read",
                        "created_at": "2026-12-08T10:00:00",
                        "finished_at": "2026-12-08T10:00:00.100000",
                    },
                    {
                        "type": "tool_result",
                        "id": "c1",
                        "name": "Read",
                        "state": "success",
                        "output": "ok",
                    },
                ],
            )
        ]
    )

    assert stats.tool_call_count == 1
    assert stats.tool_error_count == 0
    assert stats.tools["Read"].errors == 0


def test_parse_timestamp_accepts_zulu_and_naive():
    assert parse_timestamp("2026-12-08T10:00:00Z").isoformat() == (
        "2026-12-08T10:00:00"
    )
    assert parse_timestamp("2026-12-08T10:00:00").isoformat() == (
        "2026-12-08T10:00:00"
    )
    assert parse_timestamp("not-a-time") is None
```

- [ ] **Step 2: 运行测试确认失败**

Run:

```bash
cd backend
.venv/Scripts/python.exe -m pytest tests/test_trace_stats.py -v
```

Expected: FAIL with `ModuleNotFoundError: agent_platform.trace.stats`.

- [ ] **Step 3: 实现统计模块**

Create `backend/src/agent_platform/trace/stats.py`:

```python
"""Extract trace statistics from persisted AgentScope message payloads."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable

TOOL_ERROR_STATES = {"error", "denied", "interrupted"}


@dataclass
class ToolStat:
    name: str
    calls: int = 0
    errors: int = 0
    total_duration_ms: int = 0
    max_duration_ms: int = 0


@dataclass
class MessageStats:
    message_count: int = 0
    tool_call_count: int = 0
    tool_error_count: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    first_at: datetime | None = None
    last_at: datetime | None = None
    tools: dict[str, ToolStat] = field(default_factory=dict)

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    def to_dict(self) -> dict[str, Any]:
        return {
            "message_count": self.message_count,
            "tool_call_count": self.tool_call_count,
            "tool_error_count": self.tool_error_count,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "first_at": self.first_at.isoformat() if self.first_at else None,
            "last_at": self.last_at.isoformat() if self.last_at else None,
            "tools": [
                {
                    "name": tool.name,
                    "calls": tool.calls,
                    "errors": tool.errors,
                    "total_duration_ms": tool.total_duration_ms,
                    "max_duration_ms": tool.max_duration_ms,
                }
                for tool in sorted(
                    self.tools.values(),
                    key=lambda item: (-item.calls, item.name),
                )
            ],
        }


def parse_timestamp(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _duration_ms(start: Any, end: Any) -> int:
    first = parse_timestamp(start)
    last = parse_timestamp(end)
    if first is None or last is None:
        return 0
    return max(0, int((last - first).total_seconds() * 1000))


def message_stats(payload: dict[str, Any]) -> MessageStats:
    stats = MessageStats(message_count=1)
    stamps = [
        stamp
        for stamp in (
            parse_timestamp(payload.get("created_at")),
            parse_timestamp(payload.get("finished_at")),
        )
        if stamp is not None
    ]
    if stamps:
        stats.first_at = min(stamps)
        stats.last_at = max(stamps)

    usage = payload.get("usage") or {}
    stats.prompt_tokens = int(usage.get("input_tokens") or 0)
    stats.completion_tokens = int(usage.get("output_tokens") or 0)

    for block in payload.get("content") or []:
        if not isinstance(block, dict):
            continue
        kind = block.get("type")
        name = str(block.get("name") or "")
        if kind == "tool_call":
            stats.tool_call_count += 1
            tool = stats.tools.setdefault(name, ToolStat(name=name))
            tool.calls += 1
            duration = _duration_ms(
                block.get("created_at"), block.get("finished_at")
            )
            tool.total_duration_ms += duration
            tool.max_duration_ms = max(tool.max_duration_ms, duration)
        elif kind == "tool_result" and block.get("state") in TOOL_ERROR_STATES:
            stats.tool_error_count += 1
            tool = stats.tools.setdefault(name, ToolStat(name=name))
            tool.errors += 1
    return stats


def summarize(payloads: Iterable[dict[str, Any]]) -> MessageStats:
    total = MessageStats()
    for payload in payloads:
        if not isinstance(payload, dict):
            continue
        one = message_stats(payload)
        total.message_count += one.message_count
        total.tool_call_count += one.tool_call_count
        total.tool_error_count += one.tool_error_count
        total.prompt_tokens += one.prompt_tokens
        total.completion_tokens += one.completion_tokens
        for name, tool in one.tools.items():
            merged = total.tools.setdefault(name, ToolStat(name=name))
            merged.calls += tool.calls
            merged.errors += tool.errors
            merged.total_duration_ms += tool.total_duration_ms
            merged.max_duration_ms = max(
                merged.max_duration_ms, tool.max_duration_ms
            )
        if one.first_at is not None and (
            total.first_at is None or one.first_at < total.first_at
        ):
            total.first_at = one.first_at
        if one.last_at is not None and (
            total.last_at is None or one.last_at > total.last_at
        ):
            total.last_at = one.last_at
    return total
```

- [ ] **Step 4: 运行测试确认通过**

Run:

```bash
cd backend
.venv/Scripts/python.exe -m pytest tests/test_trace_stats.py -v
```

Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add backend/src/agent_platform/trace/stats.py backend/tests/test_trace_stats.py
git commit -m "feat(trace): summarize tool calls and token usage"
```

---

### Task 3: 归档存储与保留期清理

**Files:**
- Create: `backend/src/agent_platform/trace/archive.py`
- Test: `backend/tests/test_trace_archive.py`

**Interfaces:**
- Consumes: `TraceSession`, `TraceMessage`, `User`, `utcnow` from `..db.models`; `summarize`, `parse_timestamp` from `.stats`.
- Produces:
  - `ArchiveStore(session_factory)`
  - `archive_session(*, session_id, user_id, agent_id, agent_name="", workspace_id="", name="", created_at, updated_at, deleted_at=None, deleted_by=None, deleted_by_username="system", retention_days=90, messages: list[dict]) -> None`
  - `archive_message(*, session_id: str, payload: dict) -> None`
  - `get_session(session_id, user_id, agent_id=None) -> TraceSession | None`
  - `list_sessions(*, user_id, agent_id=None, start=None, end=None, offset=0, limit=20) -> tuple[list[TraceSession], int]`
  - `list_messages(session_id, *, before=None, limit=20) -> tuple[list[dict], bool]`
  - `all_messages(session_id, page_size=200) -> list[dict]`
  - `purge_expired(*, now=None, batch_size=500) -> int`

- [ ] **Step 1: 写失败测试**

Create `backend/tests/test_trace_archive.py`:

```python
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from agent_platform.app.config import Settings
from agent_platform.db.engine import (
    create_platform_engine,
    create_session_factory,
)
from agent_platform.db.models import PlatformBase, TraceMessage, TraceSession
from agent_platform.trace.archive import ArchiveStore


@pytest.fixture
async def archive_env(tmp_path):
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path}/p.db")
    engine = create_platform_engine(settings)
    async with engine.begin() as conn:
        await conn.run_sync(PlatformBase.metadata.create_all)
    yield ArchiveStore(create_session_factory(engine)), create_session_factory(
        engine
    )
    await engine.dispose()


def _messages():
    return [
        {
            "id": "m1",
            "role": "user",
            "name": "u",
            "created_at": "2026-12-08T10:00:00",
            "content": [{"type": "text", "text": "hi"}],
        },
        {
            "id": "m2",
            "role": "assistant",
            "name": "a",
            "created_at": "2026-12-08T10:00:01",
            "finished_at": "2026-12-08T10:00:02",
            "usage": {"input_tokens": 10, "output_tokens": 4},
            "content": [
                {
                    "type": "tool_call",
                    "id": "c1",
                    "name": "Bash",
                    "created_at": "2026-12-08T10:00:01",
                    "finished_at": "2026-12-08T10:00:01.500000",
                },
                {
                    "type": "tool_result",
                    "id": "c1",
                    "name": "Bash",
                    "state": "error",
                    "output": "boom",
                },
            ],
        },
    ]


async def test_archive_session_writes_stats_and_messages(archive_env):
    store, factory = archive_env
    deleted_at = datetime(2026, 12, 8, 11, 0, 0)

    await store.archive_session(
        session_id="s1",
        user_id="u1",
        agent_id="a1",
        agent_name="Demo",
        workspace_id="w1",
        name="会话 A",
        created_at=datetime(2026, 12, 8, 9, 0, 0),
        updated_at=datetime(2026, 12, 8, 10, 30, 0),
        deleted_at=deleted_at,
        deleted_by="u1",
        deleted_by_username="alice",
        retention_days=90,
        messages=_messages(),
    )

    async with factory() as session:
        row = await session.get(TraceSession, "s1")
        assert row is not None
        assert row.user_id == "u1"
        assert row.agent_name == "Demo"
        assert row.message_count == 2
        assert row.tool_call_count == 1
        assert row.tool_error_count == 1
        assert row.total_tokens == 14
        assert row.deleted_by == "u1"
        assert row.deleted_by_username == "alice"
        assert row.retention_until is not None
        assert row.retention_until > row.deleted_at

        messages = (
            await session.execute(
                select(TraceMessage).where(TraceMessage.session_id == "s1")
            )
        ).scalars().all()
        assert {message.msg_id for message in messages} == {"m1", "m2"}


async def test_archive_session_is_idempotent(archive_env):
    store, factory = archive_env
    for count in (2, 1):
        await store.archive_session(
            session_id="s1",
            user_id="u1",
            agent_id="a1",
            created_at=datetime(2026, 12, 8, 9, 0, 0),
            updated_at=datetime(2026, 12, 8, 10, 0, 0),
            retention_days=0,
            messages=_messages()[:count],
        )

    async with factory() as session:
        rows = (
            await session.execute(
                select(TraceMessage).where(TraceMessage.session_id == "s1")
            )
        ).scalars().all()
        assert len(rows) == 2
        session_row = await session.get(TraceSession, "s1")
        assert session_row.retention_until is None
        assert session_row.message_count == 2


async def test_archive_message_without_session_row(archive_env):
    store, factory = archive_env

    await store.archive_message(
        session_id="s1",
        payload={
            "id": "m9",
            "role": "user",
            "name": "u",
            "created_at": "2026-12-08T10:00:00",
            "content": [],
        },
    )

    async with factory() as session:
        row = await session.get(TraceMessage, ("s1", "m9"))
        assert row is not None
        assert row.role == "user"


async def test_list_messages_uses_before_cursor(archive_env):
    store, _ = archive_env
    await store.archive_session(
        session_id="s1",
        user_id="u1",
        agent_id="a1",
        created_at=datetime(2026, 12, 8, 9, 0, 0),
        updated_at=datetime(2026, 12, 8, 10, 0, 0),
        retention_days=0,
        messages=_messages(),
    )

    latest, has_more = await store.list_messages("s1", limit=1)
    assert has_more is True
    assert [message["id"] for message in latest] == ["m2"]

    older, has_more = await store.list_messages("s1", before="m2", limit=1)
    assert has_more is False
    assert [message["id"] for message in older] == ["m1"]


async def test_purge_expired_removes_only_due_rows(archive_env):
    store, factory = archive_env
    now = datetime(2026, 12, 8, 12, 0, 0)
    for session_id, retention_until in (
        ("expired", now - timedelta(days=1)),
        ("future", now + timedelta(days=1)),
    ):
        await store.archive_session(
            session_id=session_id,
            user_id="u1",
            agent_id="a1",
            created_at=datetime(2026, 12, 1),
            updated_at=datetime(2026, 12, 2),
            deleted_at=datetime(2026, 12, 3),
            retention_days=90,
            messages=[{"id": f"{session_id}-m", "role": "user"}],
        )

    async with factory() as session:
        expired = await session.get(TraceSession, "expired")
        expired.retention_until = now - timedelta(days=1)
        future = await session.get(TraceSession, "future")
        future.retention_until = now + timedelta(days=1)
        await session.commit()

    removed = await store.purge_expired(now=now, batch_size=10)

    assert removed == 1
    async with factory() as session:
        assert await session.get(TraceSession, "expired") is None
        assert await session.get(TraceSession, "future") is not None
        expired_messages = (
            await session.execute(
                select(TraceMessage).where(
                    TraceMessage.session_id == "expired"
                )
            )
        ).scalars().all()
        assert expired_messages == []
```

- [ ] **Step 2: 运行测试确认失败**

Run:

```bash
cd backend
.venv/Scripts/python.exe -m pytest tests/test_trace_archive.py -v
```

Expected: FAIL with `ModuleNotFoundError: agent_platform.trace.archive`.

- [ ] **Step 3: 实现 ArchiveStore**

Create `backend/src/agent_platform/trace/archive.py`:

```python
"""Persistence for archived conversations and retention cleanup."""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..db.models import (
    TraceMessage,
    TraceSession,
    User,
    utcnow,
)
from .stats import parse_timestamp, summarize


class ArchiveStore:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self._session_factory = session_factory

    async def archive_session(
        self,
        *,
        session_id: str,
        user_id: str,
        agent_id: str,
        agent_name: str = "",
        workspace_id: str = "",
        name: str = "",
        created_at: datetime,
        updated_at: datetime,
        deleted_at: datetime | None = None,
        deleted_by: str | None = None,
        deleted_by_username: str = "system",
        retention_days: int = 90,
        messages: list[dict],
    ) -> None:
        deleted_at = deleted_at or utcnow()
        retention_until = (
            deleted_at + timedelta(days=retention_days)
            if retention_days > 0
            else None
        )
        async with self._session_factory() as session:
            # A single message may already have been archived by
            # ``delete_message``. Merge it back in so session statistics
            # still cover messages the user removed individually.
            existing = (
                await session.execute(
                    select(TraceMessage).where(
                        TraceMessage.session_id == session_id
                    )
                )
            ).scalars().all()
            merged: dict[str, dict] = {
                str(item.payload.get("id")): item.payload
                for item in existing
                if item.payload.get("id")
            }
            for payload in messages:
                merged[str(payload.get("id"))] = payload
            stats = summarize(merged.values())

            owner = await session.get(User, user_id)
            row = await session.get(TraceSession, session_id)
            if row is None:
                row = TraceSession(session_id=session_id)
                session.add(row)
            row.user_id = user_id
            row.username_snapshot = owner.username if owner else ""
            row.agent_id = agent_id
            row.agent_name = agent_name
            row.workspace_id = workspace_id
            row.name = name
            row.created_at = created_at
            row.updated_at = updated_at
            row.deleted_at = deleted_at
            row.deleted_by = deleted_by
            row.deleted_by_username = deleted_by_username
            row.message_count = stats.message_count
            row.tool_call_count = stats.tool_call_count
            row.tool_error_count = stats.tool_error_count
            row.prompt_tokens = stats.prompt_tokens
            row.completion_tokens = stats.completion_tokens
            row.total_tokens = stats.total_tokens
            row.archived_at = utcnow()
            row.retention_until = retention_until
            for payload in messages:
                await self._upsert_message(session, session_id, payload)
            await session.commit()

    async def archive_message(
        self,
        *,
        session_id: str,
        payload: dict,
    ) -> None:
        async with self._session_factory() as session:
            await self._upsert_message(session, session_id, payload)
            await session.commit()

    async def _upsert_message(
        self,
        session: AsyncSession,
        session_id: str,
        payload: dict,
    ) -> None:
        msg_id = str(payload.get("id") or "")
        if not msg_id:
            return
        row = await session.get(TraceMessage, (session_id, msg_id))
        if row is None:
            row = TraceMessage(session_id=session_id, msg_id=msg_id)
            session.add(row)
        row.role = str(payload.get("role") or "")
        row.name = str(payload.get("name") or "")
        row.created_at = (
            parse_timestamp(payload.get("created_at")) or utcnow()
        )
        row.payload = payload
        row.archived_at = utcnow()

    async def get_session(
        self,
        session_id: str,
        user_id: str,
        agent_id: str | None = None,
    ) -> TraceSession | None:
        async with self._session_factory() as session:
            row = await session.get(TraceSession, session_id)
        if row is None or row.user_id != user_id:
            return None
        if agent_id is not None and row.agent_id != agent_id:
            return None
        return row

    async def list_sessions(
        self,
        *,
        user_id: str,
        agent_id: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> tuple[list[TraceSession], int]:
        stmt = select(TraceSession).where(TraceSession.user_id == user_id)
        if agent_id:
            stmt = stmt.where(TraceSession.agent_id == agent_id)
        if start is not None:
            stmt = stmt.where(TraceSession.deleted_at >= start)
        if end is not None:
            stmt = stmt.where(TraceSession.deleted_at <= end)
        async with self._session_factory() as session:
            total = await session.scalar(
                select(func.count()).select_from(stmt.subquery())
            )
            rows = (
                await session.execute(
                    stmt.order_by(TraceSession.deleted_at.desc())
                    .offset(offset)
                    .limit(limit)
                )
            ).scalars().all()
        return list(rows), int(total or 0)

    async def list_messages(
        self,
        session_id: str,
        *,
        before: str | None = None,
        limit: int = 20,
    ) -> tuple[list[dict], bool]:
        async with self._session_factory() as session:
            condition = TraceMessage.session_id == session_id
            if before is not None:
                cursor = await session.get(
                    TraceMessage, (session_id, before)
                )
                if cursor is None:
                    return [], False
                condition = and_(
                    condition,
                    or_(
                        TraceMessage.created_at < cursor.created_at,
                        and_(
                            TraceMessage.created_at == cursor.created_at,
                            TraceMessage.msg_id < before,
                        ),
                    ),
                )
            rows = (
                await session.execute(
                    select(TraceMessage)
                    .where(condition)
                    .order_by(
                        TraceMessage.created_at.desc(),
                        TraceMessage.msg_id.desc(),
                    )
                    .limit(limit + 1)
                )
            ).scalars().all()
        has_more = len(rows) > limit
        page = list(rows[:limit])
        page.reverse()
        return [row.payload for row in page], has_more

    async def all_messages(
        self,
        session_id: str,
        page_size: int = 200,
    ) -> list[dict]:
        collected: list[dict] = []
        before = None
        while True:
            page, has_more = await self.list_messages(
                session_id,
                before=before,
                limit=page_size,
            )
            if not page:
                break
            collected = page + collected
            if not has_more:
                break
            before = str(page[0].get("id") or "")
            if not before:
                break
        return collected

    async def purge_expired(
        self,
        *,
        now: datetime | None = None,
        batch_size: int = 500,
    ) -> int:
        now = now or utcnow()
        removed = 0
        while True:
            async with self._session_factory() as session:
                ids = (
                    await session.execute(
                        select(TraceSession.session_id)
                        .where(
                            TraceSession.retention_until.is_not(None),
                            TraceSession.retention_until < now,
                        )
                        .limit(batch_size)
                    )
                ).scalars().all()
                if not ids:
                    break
                await session.execute(
                    delete(TraceMessage).where(
                        TraceMessage.session_id.in_(ids)
                    )
                )
                await session.execute(
                    delete(TraceSession).where(
                        TraceSession.session_id.in_(ids)
                    )
                )
                await session.commit()
            removed += len(ids)
            if len(ids) < batch_size:
                break
        return removed
```

- [ ] **Step 4: 运行测试确认通过**

Run:

```bash
cd backend
.venv/Scripts/python.exe -m pytest tests/test_trace_archive.py -v
```

Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add backend/src/agent_platform/trace/archive.py backend/tests/test_trace_archive.py
git commit -m "feat(trace): archive sessions and purge by retention"
```

---

### Task 4: 删除时归档的 Storage

**Files:**
- Create: `backend/src/agent_platform/trace/storage.py`
- Test: `backend/tests/test_trace_storage.py`

**Interfaces:**
- Consumes: `AsyncSQLAlchemyStorage`; `ArchiveStore` from `.archive`.
- Produces:
  - `delete_actor(user_id: str | None, username: str)` context manager.
  - `ArchivingStorage(url, *, archive_store, retention_days=90, **kwargs)` overriding `delete_session` / `delete_message`.

- [ ] **Step 1: 写失败测试**

Create `backend/tests/test_trace_storage.py`:

```python
import pytest
from sqlalchemy import select

from agentscope.app.storage import SessionConfig
from agentscope.message import Msg, TextBlock, ToolCallBlock

from agent_platform.app.config import Settings
from agent_platform.db.engine import (
    create_platform_engine,
    create_session_factory,
)
from agent_platform.db.models import PlatformBase, TraceMessage, TraceSession
from agent_platform.trace.archive import ArchiveStore
from agent_platform.trace.storage import ArchivingStorage, delete_actor

USER_ID = "u" * 32
AGENT_ID = "agent-1"


def _config(name="会话"):
    return SessionConfig(workspace_id="w1", name=name)


async def _make_storage(tmp_path, archive_store=None, retention_days=90):
    url = f"sqlite+aiosqlite:///{tmp_path}/p.db"
    engine = create_platform_engine(Settings(database_url=url))
    async with engine.begin() as conn:
        await conn.run_sync(PlatformBase.metadata.create_all)
    factory = create_session_factory(engine)
    store = archive_store or ArchiveStore(factory)
    storage = ArchivingStorage(
        url,
        archive_store=store,
        retention_days=retention_days,
    )
    return engine, factory, storage


async def test_delete_session_archives_all_messages(tmp_path):
    engine, factory, storage = await _make_storage(tmp_path)
    async with storage:
        await storage.upsert_session(
            USER_ID, AGENT_ID, _config(), session_id="s" * 32
        )
        await storage.upsert_message(
            USER_ID,
            "s" * 32,
            Msg(
                name="user",
                role="user",
                content=[TextBlock(text="hello")],
                id="m1",
            ),
        )
        await storage.upsert_message(
            USER_ID,
            "s" * 32,
            Msg(
                name="assistant",
                role="assistant",
                content=[
                    ToolCallBlock(id="c1", name="Bash", input="{}"),
                ],
                id="m2",
            ),
        )

        with delete_actor(USER_ID, "alice"):
            assert await storage.delete_session(
                USER_ID, AGENT_ID, "s" * 32
            )

        assert await storage.get_session(USER_ID, AGENT_ID, "s" * 32) is None

    async with factory() as session:
        row = await session.get(TraceSession, "s" * 32)
        assert row is not None
        assert row.deleted_by == USER_ID
        assert row.deleted_by_username == "alice"
        assert row.message_count == 2
        messages = (
            await session.execute(
                select(TraceMessage).where(
                    TraceMessage.session_id == "s" * 32
                )
            )
        ).scalars().all()
        assert {message.msg_id for message in messages} == {"m1", "m2"}

    await engine.dispose()


async def test_delete_message_archives_before_deleting(tmp_path):
    engine, factory, storage = await _make_storage(tmp_path)
    async with storage:
        await storage.upsert_session(
            USER_ID, AGENT_ID, _config(), session_id="s" * 32
        )
        await storage.upsert_message(
            USER_ID,
            "s" * 32,
            Msg(
                name="user",
                role="user",
                content=[TextBlock(text="hello")],
                id="m1",
            ),
        )

        assert await storage.delete_message(USER_ID, "s" * 32, "m1")
        assert await storage.get_message(USER_ID, "s" * 32, "m1") is None

    async with factory() as session:
        row = await session.get(TraceMessage, ("s" * 32, "m1"))
        assert row is not None
        assert row.payload["content"][0]["text"] == "hello"

    await engine.dispose()


class _FailingStore:
    async def archive_session(self, **kwargs):
        raise RuntimeError("archive unavailable")


async def test_archive_failure_blocks_delete(tmp_path):
    engine, factory, _ = await _make_storage(tmp_path)
    storage = ArchivingStorage(
        f"sqlite+aiosqlite:///{tmp_path}/p.db",
        archive_store=_FailingStore(),
        retention_days=90,
    )
    async with storage:
        await storage.upsert_session(
            USER_ID, AGENT_ID, _config(), session_id="s" * 32
        )
        with pytest.raises(RuntimeError):
            await storage.delete_session(USER_ID, AGENT_ID, "s" * 32)

        assert (
            await storage.get_session(USER_ID, AGENT_ID, "s" * 32)
            is not None
        )

    await engine.dispose()
```

- [ ] **Step 2: 运行测试确认失败**

Run:

```bash
cd backend
.venv/Scripts/python.exe -m pytest tests/test_trace_storage.py -v
```

Expected: FAIL with `ModuleNotFoundError: agent_platform.trace.storage`.

- [ ] **Step 3: 实现 ArchivingStorage**

Create `backend/src/agent_platform/trace/storage.py`:

```python
"""Storage wrapper that archives conversations before deletion."""

from __future__ import annotations

import contextvars
from contextlib import contextmanager
from typing import Awaitable, Callable, Iterator

from agentscope.app.storage import AsyncSQLAlchemyStorage

from ..db.models import utcnow
from .archive import ArchiveStore

_actor: contextvars.ContextVar[tuple[str | None, str]] = contextvars.ContextVar(
    "delete_actor",
    default=(None, "system"),
)

AgentNameResolver = Callable[[str, str], Awaitable[str]]


@contextmanager
def delete_actor(user_id: str | None, username: str) -> Iterator[None]:
    token = _actor.set((user_id, username))
    try:
        yield
    finally:
        _actor.reset(token)


class ArchivingStorage(AsyncSQLAlchemyStorage):
    def __init__(
        self,
        *args,
        archive_store: ArchiveStore,
        retention_days: int = 90,
        **kwargs,
    ) -> None:
        super().__init__(*args, **kwargs)
        self._archive_store = archive_store
        self._retention_days = retention_days
        self._agent_name_resolver: AgentNameResolver | None = None

    def set_agent_name_resolver(
        self,
        resolver: AgentNameResolver,
    ) -> None:
        self._agent_name_resolver = resolver

    async def delete_session(
        self,
        user_id: str,
        agent_id: str,
        session_id: str,
    ) -> bool:
        record = await self.get_session(user_id, agent_id, session_id)
        if record is None:
            return await super().delete_session(
                user_id, agent_id, session_id
            )

        agent_name = ""
        if self._agent_name_resolver is not None:
            try:
                agent_name = await self._agent_name_resolver(
                    user_id, agent_id
                )
            except Exception:  # pragma: no cover - cosmetic only
                agent_name = ""

        messages = await self._all_messages(user_id, session_id)
        actor_id, actor_name = _actor.get()
        await self._archive_store.archive_session(
            session_id=session_id,
            user_id=user_id,
            agent_id=agent_id,
            agent_name=agent_name,
            workspace_id=record.config.workspace_id,
            name=record.config.name,
            created_at=record.created_at,
            updated_at=record.updated_at,
            deleted_at=utcnow(),
            deleted_by=actor_id,
            deleted_by_username=actor_name,
            retention_days=self._retention_days,
            messages=[
                message.model_dump(mode="json") for message in messages
            ],
        )
        return await super().delete_session(user_id, agent_id, session_id)

    async def delete_message(
        self,
        user_id: str,
        session_id: str,
        message_id: str,
    ) -> bool:
        message = await self.get_message(user_id, session_id, message_id)
        if message is not None:
            await self._archive_store.archive_message(
                session_id=session_id,
                payload=message.model_dump(mode="json"),
            )
        return await super().delete_message(
            user_id, session_id, message_id
        )

    async def _all_messages(self, user_id: str, session_id: str) -> list:
        collected = []
        before = None
        for _ in range(100):
            page, has_more = await self.list_messages(
                user_id,
                session_id,
                limit=200,
                before=before,
            )
            if not page:
                break
            collected = page + collected
            if not has_more:
                break
            before = page[0].id
        return collected
```

- [ ] **Step 4: 运行测试确认通过**

Run:

```bash
cd backend
.venv/Scripts/python.exe -m pytest tests/test_trace_storage.py -v
```

Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add backend/src/agent_platform/trace/storage.py backend/tests/test_trace_storage.py
git commit -m "feat(trace): archive conversations before deletion"
```

---

### Task 5: 在线/归档查询服务

**Files:**
- Create: `backend/src/agent_platform/trace/service.py`
- Test: `backend/tests/test_trace_service.py`

**Interfaces:**
- Consumes: `AgentAssignment`, `TraceSession` from `..db.models`; `ArchiveStore`; `summarize`, `parse_timestamp`.
- Produces: `TraceService(storage=..., archive_store=..., session_factory=..., settings=...)` with:
  - `list_sessions(*, user_id, agent_id=None, scope="all", start=None, end=None, page=1, page_size=20) -> dict`
  - `list_messages(*, user_id, session_id, agent_id=None, before=None, limit=20) -> dict`
  - `summary(*, user_id, session_id, agent_id=None) -> dict`

- [ ] **Step 1: 写失败测试**

Create `backend/tests/test_trace_service.py`:

```python
from datetime import datetime

from sqlalchemy import select

from agentscope.app.storage import SessionConfig
from agentscope.message import Msg, TextBlock

from agent_platform.db.models import (
    AgentAssignment,
    User,
)
from agent_platform.security.auth import hash_password
from agent_platform.trace.archive import ArchiveStore
from agent_platform.trace.service import TraceService
from tests.test_admin_users import _admin_id, _seed_agent


async def _seed(app, username="traceuser"):
    admin_id = await _admin_id(app)
    agent_id = await _seed_agent(app, admin_id, "Trace Agent")
    user_id = "u" * 32
    async with app.state.platform_session_factory() as session:
        user = await session.get(User, user_id)
        if user is None:
            session.add(
                User(
                    id=user_id,
                    username=username,
                    password_hash=hash_password("trace123"),
                    display_name="Trace User",
                    role="user",
                )
            )
        session.add(
            AgentAssignment(
                id="a" * 32,
                user_id=user_id,
                owner_id=admin_id,
                agent_id=agent_id,
            )
        )
        await session.commit()
    return user_id, agent_id


def _service(app):
    return TraceService(
        storage=app.state.storage,
        archive_store=ArchiveStore(app.state.platform_session_factory),
        session_factory=app.state.platform_session_factory,
        settings=app.state.settings,
    )


async def test_service_merges_live_and_archived(app):
    user_id, agent_id = await _seed(app)
    live_id = "l" * 32
    archived_id = "r" * 32

    await app.state.storage.upsert_session(
        user_id,
        agent_id,
        SessionConfig(workspace_id="w-live", name="在线会话"),
        session_id=live_id,
    )
    await app.state.storage.upsert_message(
        user_id,
        live_id,
        Msg(
            name="user",
            role="user",
            content=[TextBlock(text="你好")],
            id="m1",
        ),
    )

    archive = ArchiveStore(app.state.platform_session_factory)
    await archive.archive_session(
        session_id=archived_id,
        user_id=user_id,
        agent_id=agent_id,
        agent_name="Trace Agent",
        workspace_id="w-archived",
        name="已删除会话",
        created_at=datetime(2026, 12, 1, 9, 0, 0),
        updated_at=datetime(2026, 12, 1, 10, 0, 0),
        deleted_at=datetime(2026, 12, 2, 10, 0, 0),
        retention_days=90,
        messages=[
            {
                "id": "m1",
                "role": "user",
                "name": "user",
                "content": [{"type": "text", "text": "旧消息"}],
                "created_at": "2026-12-01T09:00:00",
            }
        ],
    )

    service = _service(app)
    listing = await service.list_sessions(user_id=user_id)

    assert listing["total"] == 2
    assert {item["source"] for item in listing["items"]} == {
        "live",
        "archived",
    }

    live_messages = await service.list_messages(
        user_id=user_id,
        session_id=live_id,
        agent_id=agent_id,
    )
    assert live_messages["source"] == "live"
    assert live_messages["messages"][0]["content"][0]["text"] == "你好"

    archived_messages = await service.list_messages(
        user_id=user_id,
        session_id=archived_id,
        agent_id=agent_id,
    )
    assert archived_messages["source"] == "archived"
    assert archived_messages["messages"][0]["content"][0]["text"] == "旧消息"

    live_summary = await service.summary(
        user_id=user_id,
        session_id=live_id,
        agent_id=agent_id,
    )
    assert live_summary["source"] == "live"
    assert live_summary["message_count"] == 1

    archived_summary = await service.summary(
        user_id=user_id,
        session_id=archived_id,
        agent_id=agent_id,
    )
    assert archived_summary["source"] == "archived"
    assert archived_summary["message_count"] == 1


async def test_service_rejects_unknown_session(app):
    user_id, agent_id = await _seed(app, username="traceuser2")
    service = _service(app)

    try:
        await service.list_messages(
            user_id=user_id,
            session_id="x" * 32,
            agent_id=agent_id,
        )
    except KeyError:
        pass
    else:
        raise AssertionError("expected KeyError")
```

- [ ] **Step 2: 运行测试确认失败**

Run:

```bash
cd backend
.venv/Scripts/python.exe -m pytest tests/test_trace_service.py -v
```

Expected: FAIL with `ModuleNotFoundError: agent_platform.trace.service`.

- [ ] **Step 3: 实现 TraceService**

Create `backend/src/agent_platform/trace/service.py`:

```python
"""Read-side service that merges live and archived conversations."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..db.models import AgentAssignment, TraceSession
from .archive import ArchiveStore
from .stats import summarize

Scope = Literal["live", "archived", "all"]
SUMMARY_TTL_SECONDS = 60.0


def _naive(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _duration_seconds(
    first: datetime | None,
    last: datetime | None,
) -> int:
    if first is None or last is None:
        return 0
    return max(0, int((last - first).total_seconds()))


class TraceService:
    def __init__(
        self,
        *,
        storage: Any,
        archive_store: ArchiveStore,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Any,
    ) -> None:
        self._storage = storage
        self._archive = archive_store
        self._session_factory = session_factory
        self._settings = settings
        self._summary_cache: dict[
            tuple[str, str, str], tuple[float, dict[str, Any]]
        ] = {}

    async def _assignments(self, user_id: str) -> list[AgentAssignment]:
        async with self._session_factory() as session:
            rows = (
                await session.execute(
                    select(AgentAssignment).where(
                        AgentAssignment.user_id == user_id
                    )
                )
            ).scalars().all()
        return list(rows)

    async def _agent_names(self, user_id: str) -> dict[str, str]:
        names: dict[str, str] = {}
        for assignment in await self._assignments(user_id):
            record = await self._storage.get_agent(
                assignment.owner_id, assignment.agent_id
            )
            if record is not None:
                names[assignment.agent_id] = record.data.name
        return names

    async def _agent_name(self, user_id: str, agent_id: str) -> str:
        return (await self._agent_names(user_id)).get(agent_id, "")

    async def _live_records(
        self,
        user_id: str,
        agent_id: str | None,
    ) -> list[Any]:
        records: dict[str, Any] = {}
        for assignment in await self._assignments(user_id):
            if agent_id and assignment.agent_id != agent_id:
                continue
            for record in await self._storage.list_sessions(
                user_id, assignment.agent_id
            ):
                records[record.id] = record
        return list(records.values())

    async def _find_live(
        self,
        user_id: str,
        session_id: str,
        agent_id: str | None,
    ) -> Any | None:
        if agent_id:
            record = await self._storage.get_session(
                user_id, agent_id, session_id
            )
            if record is not None and record.agent_id == agent_id:
                return record
            return None
        for assignment in await self._assignments(user_id):
            record = await self._storage.get_session(
                user_id, assignment.agent_id, session_id
            )
            if record is not None:
                return record
        return None

    def _live_item(self, record: Any, agent_name: str) -> dict[str, Any]:
        return {
            "session_id": record.id,
            "source": "live",
            "user_id": record.user_id,
            "agent_id": record.agent_id,
            "agent_name": agent_name or record.agent_id,
            "workspace_id": record.config.workspace_id,
            "name": record.config.name,
            "created_at": _iso(record.created_at),
            "updated_at": _iso(record.updated_at),
            "deleted_at": None,
            "deleted_by_username": None,
            "message_count": None,
            "tool_call_count": None,
            "tool_error_count": None,
            "status": "active",
        }

    def _archived_item(self, row: TraceSession) -> dict[str, Any]:
        return {
            "session_id": row.session_id,
            "source": "archived",
            "user_id": row.user_id,
            "agent_id": row.agent_id,
            "agent_name": row.agent_name or row.agent_id,
            "workspace_id": row.workspace_id,
            "name": row.name,
            "created_at": _iso(row.created_at),
            "updated_at": _iso(row.updated_at),
            "deleted_at": _iso(row.deleted_at),
            "deleted_by_username": row.deleted_by_username,
            "message_count": row.message_count,
            "tool_call_count": row.tool_call_count,
            "tool_error_count": row.tool_error_count,
            "status": "archived",
        }

    async def list_sessions(
        self,
        *,
        user_id: str,
        agent_id: str | None = None,
        scope: Scope = "all",
        start: datetime | None = None,
        end: datetime | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        start = _naive(start)
        end = _naive(end)
        items: list[dict[str, Any]] = []

        if scope in ("live", "all"):
            names = await self._agent_names(user_id)
            for record in await self._live_records(user_id, agent_id):
                stamp = record.updated_at or record.created_at
                if start is not None and stamp < start:
                    continue
                if end is not None and stamp > end:
                    continue
                items.append(
                    self._live_item(
                        record, names.get(record.agent_id, "")
                    )
                )

        if scope in ("archived", "all"):
            rows, _ = await self._archive.list_sessions(
                user_id=user_id,
                agent_id=agent_id,
                start=start,
                end=end,
                offset=0,
                limit=10000,
            )
            items.extend(self._archived_item(row) for row in rows)

        items.sort(
            key=lambda item: item["updated_at"] or item["created_at"] or "",
            reverse=True,
        )
        total = len(items)
        offset = (page - 1) * page_size
        return {
            "items": items[offset : offset + page_size],
            "total": total,
            "page": page,
            "page_size": page_size,
        }

    async def list_messages(
        self,
        *,
        user_id: str,
        session_id: str,
        agent_id: str | None = None,
        before: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        record = await self._find_live(user_id, session_id, agent_id)
        if record is not None:
            page, has_more = await self._storage.list_messages(
                user_id,
                session_id,
                limit=limit,
                before=before,
            )
            payloads = [
                message.model_dump(mode="json") for message in page
            ]
            return {
                "source": "live",
                "session": self._live_item(
                    record,
                    await self._agent_name(user_id, record.agent_id),
                ),
                "messages": payloads,
                "has_more": has_more,
                "next_before": (
                    payloads[0].get("id")
                    if has_more and payloads
                    else None
                ),
            }

        row = await self._archive.get_session(
            session_id, user_id, agent_id
        )
        if row is None:
            raise KeyError(session_id)
        payloads, has_more = await self._archive.list_messages(
            session_id,
            before=before,
            limit=limit,
        )
        return {
            "source": "archived",
            "session": self._archived_item(row),
            "messages": payloads,
            "has_more": has_more,
            "next_before": (
                payloads[0].get("id") if has_more and payloads else None
            ),
        }

    async def _all_live_payloads(
        self,
        user_id: str,
        session_id: str,
    ) -> list[dict[str, Any]]:
        collected: list[dict[str, Any]] = []
        before = None
        while True:
            page, has_more = await self._storage.list_messages(
                user_id,
                session_id,
                limit=200,
                before=before,
            )
            if not page:
                break
            collected = [
                message.model_dump(mode="json") for message in page
            ] + collected
            if not has_more:
                break
            before = page[0].id
        return collected

    async def summary(
        self,
        *,
        user_id: str,
        session_id: str,
        agent_id: str | None = None,
    ) -> dict[str, Any]:
        record = await self._find_live(user_id, session_id, agent_id)
        if record is not None:
            cache_key = (user_id, session_id, agent_id or "")
            now = time.monotonic()
            cached = self._summary_cache.get(cache_key)
            if cached is not None and cached[0] > now:
                return cached[1]
            stats = summarize(
                await self._all_live_payloads(user_id, session_id)
            )
            data = stats.to_dict()
            result = {
                "source": "live",
                "message_count": data["message_count"],
                "tool_call_count": data["tool_call_count"],
                "tool_error_count": data["tool_error_count"],
                "prompt_tokens": data["prompt_tokens"],
                "completion_tokens": data["completion_tokens"],
                "total_tokens": data["total_tokens"],
                "started_at": data["first_at"],
                "last_message_at": data["last_at"],
                "duration_seconds": _duration_seconds(
                    stats.first_at, stats.last_at
                ),
                "tools": data["tools"],
            }
            self._summary_cache[cache_key] = (
                now + SUMMARY_TTL_SECONDS,
                result,
            )
            return result

        row = await self._archive.get_session(
            session_id, user_id, agent_id
        )
        if row is None:
            raise KeyError(session_id)
        stats = summarize(await self._archive.all_messages(session_id))
        data = stats.to_dict()
        return {
            "source": "archived",
            "message_count": row.message_count,
            "tool_call_count": row.tool_call_count,
            "tool_error_count": row.tool_error_count,
            "prompt_tokens": row.prompt_tokens,
            "completion_tokens": row.completion_tokens,
            "total_tokens": row.total_tokens,
            "started_at": data["first_at"] or _iso(row.created_at),
            "last_message_at": data["last_at"],
            "duration_seconds": _duration_seconds(
                stats.first_at, stats.last_at
            ),
            "tools": data["tools"],
        }
```

- [ ] **Step 4: 运行测试确认通过**

Run:

```bash
cd backend
.venv/Scripts/python.exe -m pytest tests/test_trace_service.py -v
```

Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add backend/src/agent_platform/trace/service.py backend/tests/test_trace_service.py
git commit -m "feat(trace): merge live and archived conversation queries"
```

---

### Task 6: 保留期后台任务

**Files:**
- Create: `backend/src/agent_platform/trace/retention.py`
- Test: `backend/tests/test_trace_retention.py`

**Interfaces:**
- Consumes: `ArchiveStore.purge_expired(*, now=None, batch_size=500)`.
- Produces: `ArchiveRetentionTask(archive_store, *, interval_seconds, batch_size)` with `run()` and `purge_once()`.

- [ ] **Step 1: 写失败测试**

Create `backend/tests/test_trace_retention.py`:

```python
from unittest.mock import AsyncMock

from agent_platform.trace.retention import ArchiveRetentionTask


async def test_purge_once_delegates_to_store():
    store = AsyncMock()
    store.purge_expired.return_value = 3
    task = ArchiveRetentionTask(
        store,
        interval_seconds=86400,
        batch_size=50,
    )

    assert await task.purge_once() == 3
    store.purge_expired.assert_awaited_once_with(batch_size=50)


async def test_purge_once_swallows_store_errors():
    store = AsyncMock()
    store.purge_expired.side_effect = RuntimeError("db down")
    task = ArchiveRetentionTask(
        store,
        interval_seconds=86400,
        batch_size=50,
    )

    assert await task.purge_once() == 0
```

- [ ] **Step 2: 运行测试确认失败**

Run:

```bash
cd backend
.venv/Scripts/python.exe -m pytest tests/test_trace_retention.py -v
```

Expected: FAIL with `ModuleNotFoundError: agent_platform.trace.retention`.

- [ ] **Step 3: 实现清理任务**

Create `backend/src/agent_platform/trace/retention.py`:

```python
"""Background task that removes expired conversation archives."""

from __future__ import annotations

import asyncio
import logging

from .archive import ArchiveStore

logger = logging.getLogger(__name__)


class ArchiveRetentionTask:
    def __init__(
        self,
        archive_store: ArchiveStore,
        *,
        interval_seconds: int,
        batch_size: int,
    ) -> None:
        self._store = archive_store
        self._interval = max(60, interval_seconds)
        self._batch_size = max(1, batch_size)

    async def run(self) -> None:
        while True:
            await self.purge_once()
            await asyncio.sleep(self._interval)

    async def purge_once(self) -> int:
        try:
            removed = await self._store.purge_expired(
                batch_size=self._batch_size
            )
        except Exception:
            logger.exception("conversation archive retention purge failed")
            return 0
        if removed:
            logger.info(
                "conversation archive retention removed %s sessions",
                removed,
            )
        return removed
```

- [ ] **Step 4: 运行测试确认通过**

Run:

```bash
cd backend
.venv/Scripts/python.exe -m pytest tests/test_trace_retention.py -v
```

Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add backend/src/agent_platform/trace/retention.py backend/tests/test_trace_retention.py
git commit -m "feat(trace): add archive retention task"
```

---

### Task 7: 管理端 API 与运行时装配

**Files:**
- Create: `backend/src/agent_platform/trace/api.py`
- Modify: `backend/src/agent_platform/app/config.py`
- Modify: `backend/src/agent_platform/app/runtime.py`
- Modify: `backend/src/agent_platform/api/middleware.py`
- Test: `backend/tests/test_trace_api.py`

**Interfaces:**
- Consumes: `TraceService`, `ArchivingStorage`, `ArchiveStore`, `ArchiveRetentionTask`, `delete_actor`.
- Produces:
  - `app.state.trace_service`
  - `app.state.archive_store`
  - Routes `GET /api/admin/traces/sessions`, `GET /api/admin/traces/sessions/{session_id}/messages`, `GET /api/admin/traces/sessions/{session_id}/summary`.
  - `trace.view` 审计写入。

- [ ] **Step 1: 写失败测试**

Create `backend/tests/test_trace_api.py`:

```python
from datetime import datetime

from sqlalchemy import select

from agentscope.app.storage import SessionConfig
from agentscope.message import Msg, TextBlock

from agent_platform.db.models import (
    AgentAssignment,
    AuditLog,
    User,
)
from agent_platform.security.auth import hash_password
from tests.test_admin_users import _admin_id, _seed_agent
from tests.test_auth_api import auth, login


async def _setup(client, app, username="traceuser"):
    admin_token = await login(client)
    admin_id = await _admin_id(app)
    agent_id = await _seed_agent(app, admin_id, "Trace Agent")
    user_id = "u" * 32
    async with app.state.platform_session_factory() as session:
        user = await session.get(User, user_id)
        if user is None:
            session.add(
                User(
                    id=user_id,
                    username=username,
                    password_hash=hash_password("trace123"),
                    display_name="Trace User",
                    role="user",
                )
            )
        session.add(
            AgentAssignment(
                id="a" * 32,
                user_id=user_id,
                owner_id=admin_id,
                agent_id=agent_id,
            )
        )
        await session.commit()
    return admin_token, user_id, agent_id


async def _seed_session(app, user_id, agent_id, session_id=None):
    session_id = session_id or "s" * 32
    await app.state.storage.upsert_session(
        user_id,
        agent_id,
        SessionConfig(workspace_id="w1", name="测试会话"),
        session_id=session_id,
    )
    await app.state.storage.upsert_message(
        user_id,
        session_id,
        Msg(
            name="user",
            role="user",
            content=[TextBlock(text="你好")],
            id="m1",
        ),
    )
    return session_id


async def test_admin_lists_and_reads_live_session(client, app):
    token, user_id, agent_id = await _setup(client, app)
    session_id = await _seed_session(app, user_id, agent_id)

    listing = await client.get(
        "/api/admin/traces/sessions",
        headers=auth(token),
        params={"user_id": user_id},
    )
    assert listing.status_code == 200, listing.text
    body = listing.json()
    assert body["total"] == 1
    assert body["items"][0]["session_id"] == session_id
    assert body["items"][0]["source"] == "live"

    messages = await client.get(
        f"/api/admin/traces/sessions/{session_id}/messages",
        headers=auth(token),
        params={"user_id": user_id, "agent_id": agent_id},
    )
    assert messages.status_code == 200, messages.text
    assert messages.json()["source"] == "live"
    assert messages.json()["messages"][0]["content"][0]["text"] == "你好"

    summary = await client.get(
        f"/api/admin/traces/sessions/{session_id}/summary",
        headers=auth(token),
        params={"user_id": user_id, "agent_id": agent_id},
    )
    assert summary.status_code == 200, summary.text
    assert summary.json()["message_count"] == 1


async def test_admin_reads_archived_session_after_delete(client, app):
    token, user_id, agent_id = await _setup(client, app, "traceuser2")
    session_id = await _seed_session(app, user_id, agent_id)

    assert await app.state.storage.delete_session(
        user_id, agent_id, session_id
    )

    listing = await client.get(
        "/api/admin/traces/sessions",
        headers=auth(token),
        params={"user_id": user_id, "scope": "archived"},
    )
    assert listing.status_code == 200, listing.text
    assert listing.json()["items"][0]["source"] == "archived"

    messages = await client.get(
        f"/api/admin/traces/sessions/{session_id}/messages",
        headers=auth(token),
        params={"user_id": user_id, "agent_id": agent_id},
    )
    assert messages.status_code == 200, messages.text
    assert messages.json()["source"] == "archived"
    assert messages.json()["messages"][0]["content"][0]["text"] == "你好"


async def test_messages_view_is_audited(client, app):
    token, user_id, agent_id = await _setup(client, app, "traceuser3")
    session_id = await _seed_session(app, user_id, agent_id)

    response = await client.get(
        f"/api/admin/traces/sessions/{session_id}/messages",
        headers=auth(token),
        params={"user_id": user_id, "agent_id": agent_id},
    )
    assert response.status_code == 200, response.text

    async with app.state.platform_session_factory() as session:
        logs = (
            await session.execute(
                select(AuditLog).where(AuditLog.action == "trace.view")
            )
        ).scalars().all()
    assert len(logs) == 1
    assert logs[0].resource_id == session_id
    assert logs[0].detail["target_user_id"] == user_id


async def test_non_admin_cannot_read_traces(client, app):
    _, user_id, _ = await _setup(client, app, "traceuser4")
    user_token = await login(client, "traceuser4", "trace123")

    response = await client.get(
        "/api/admin/traces/sessions",
        headers=auth(user_token),
        params={"user_id": user_id},
    )
    assert response.status_code == 403


async def test_other_users_session_is_not_readable(client, app):
    token, user_id, agent_id = await _setup(client, app, "traceuser5")
    other_user_id = "o" * 32
    async with app.state.platform_session_factory() as session:
        session.add(
            User(
                id=other_user_id,
                username="traceother",
                password_hash=hash_password("trace123"),
                role="user",
            )
        )
        await session.commit()
    session_id = await _seed_session(
        app, user_id, agent_id, session_id="q" * 32
    )

    response = await client.get(
        f"/api/admin/traces/sessions/{session_id}/messages",
        headers=auth(token),
        params={"user_id": other_user_id, "agent_id": agent_id},
    )
    assert response.status_code == 404
```

- [ ] **Step 2: 运行测试确认失败**

Run:

```bash
cd backend
.venv/Scripts/python.exe -m pytest tests/test_trace_api.py -v
```

Expected: FAIL with `404`（路由不存在）或 `AttributeError: trace_service`。

- [ ] **Step 3: 增加配置项**

In `backend/src/agent_platform/app/config.py`, after `admin_web_dist: str = ""`:

```python
    conversation_archive_retention_days: int = 90
    conversation_archive_purge_interval_seconds: int = 86400
    conversation_archive_purge_batch_size: int = 500
```

- [ ] **Step 4: 实现 API 路由**

Create `backend/src/agent_platform/trace/api.py`:

```python
"""Admin conversation-tracing endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from ..security.audit import write_audit
from ..security.auth import require_admin

router = APIRouter(
    prefix="/api/admin/traces",
    tags=["admin-traces"],
    dependencies=[Depends(require_admin)],
)


@router.get("/sessions")
async def list_sessions(
    request: Request,
    user_id: str = Query(...),
    agent_id: str | None = None,
    scope: Literal["live", "archived", "all"] = "all",
    start: datetime | None = Query(None, alias="from"),
    end: datetime | None = Query(None, alias="to"),
    page: int = 1,
    page_size: int = 20,
) -> dict:
    page = max(page, 1)
    page_size = min(max(page_size, 1), 50)
    return await request.app.state.trace_service.list_sessions(
        user_id=user_id,
        agent_id=agent_id,
        scope=scope,
        start=start,
        end=end,
        page=page,
        page_size=page_size,
    )


@router.get("/sessions/{session_id}/messages")
async def list_messages(
    session_id: str,
    request: Request,
    user_id: str = Query(...),
    agent_id: str | None = None,
    before: str | None = None,
    limit: int = 20,
    current: dict = Depends(require_admin),
) -> dict:
    limit = min(max(limit, 1), 50)
    try:
        body = await request.app.state.trace_service.list_messages(
            user_id=user_id,
            session_id=session_id,
            agent_id=agent_id,
            before=before,
            limit=limit,
        )
    except KeyError:
        raise HTTPException(status_code=404, detail="会话不存在")

    await write_audit(
        request.app.state.platform_session_factory,
        user_id=current["id"],
        username=current["username"],
        action="trace.view",
        resource_type="session",
        resource_id=session_id,
        detail={
            "target_user_id": user_id,
            "agent_id": agent_id,
            "source": body["source"],
            "before": before,
            "limit": limit,
        },
        ip=request.client.host if request.client else None,
    )
    return body


@router.get("/sessions/{session_id}/summary")
async def session_summary(
    session_id: str,
    request: Request,
    user_id: str = Query(...),
    agent_id: str | None = None,
) -> dict:
    try:
        return await request.app.state.trace_service.summary(
            user_id=user_id,
            session_id=session_id,
            agent_id=agent_id,
        )
    except KeyError:
        raise HTTPException(status_code=404, detail="会话不存在")
```

- [ ] **Step 5: 装配运行时**

In `backend/src/agent_platform/app/runtime.py`:

Replace:

```python
from agentscope.app.storage import AsyncSQLAlchemyStorage
```

with:

```python
from ..trace.archive import ArchiveStore
from ..trace.api import router as trace_router
from ..trace.retention import ArchiveRetentionTask
from ..trace.service import TraceService
from ..trace.storage import ArchivingStorage
```

Replace:

```python
    storage = AsyncSQLAlchemyStorage(settings.database_url, create_tables=True)
```

with:

```python
    archive_store = ArchiveStore(session_factory)
    storage = ArchivingStorage(
        settings.database_url,
        create_tables=True,
        archive_store=archive_store,
        retention_days=settings.conversation_archive_retention_days,
    )
```

After:

```python
    app.state.settings = settings
    app.state.platform_engine = engine
    app.state.platform_session_factory = session_factory
```

add:

```python
    app.state.archive_store = archive_store
    app.state.trace_service = TraceService(
        storage=storage,
        archive_store=archive_store,
        session_factory=session_factory,
        settings=settings,
    )

    async def _resolve_agent_name(user_id: str, agent_id: str) -> str:
        # A user may own an agent directly (admin-owned agents are not
        # necessarily assigned to themselves).
        owned = await storage.get_agent(user_id, agent_id)
        if owned is not None:
            return owned.data.name
        async with session_factory() as session:
            assignment = await session.scalar(
                select(AgentAssignment).where(
                    AgentAssignment.user_id == user_id,
                    AgentAssignment.agent_id == agent_id,
                )
            )
        if assignment is None:
            return ""
        record = await storage.get_agent(assignment.owner_id, agent_id)
        return record.data.name if record is not None else ""

    storage.set_agent_name_resolver(_resolve_agent_name)
```

At the top of `runtime.py`, add the SQLAlchemy imports:

```python
from sqlalchemy import select
```

and:

```python
from ..db.models import AgentAssignment
```

Add router registration next to the other `include_router` calls:

```python
    app.include_router(trace_router)
```

Inside `combined_lifespan`, after `reaper_task = (...)`:

```python
            retention_task = None
            if settings.conversation_archive_retention_days > 0:
                retention_task = asyncio.create_task(
                    ArchiveRetentionTask(
                        archive_store,
                        interval_seconds=(
                            settings.conversation_archive_purge_interval_seconds
                        ),
                        batch_size=(
                            settings.conversation_archive_purge_batch_size
                        ),
                    ).run()
                )
```

Inside the `finally` block, after the reaper cancellation:

```python
                if retention_task is not None:
                    retention_task.cancel()
                    with suppress(asyncio.CancelledError):
                        await retention_task
```

- [ ] **Step 6: 记录删除操作者**

In `backend/src/agent_platform/api/middleware.py`, add import:

```python
from ..trace.storage import delete_actor
```

Replace the final block of `AuthMiddleware.__call__`:

```python
        scope.setdefault("state", {})["user"] = user
        headers = [
            (key, value)
            for key, value in scope.get("headers", [])
            if key.lower() != b"x-user-id"
        ]
        headers.append((b"x-user-id", user["id"].encode("utf-8")))
        scope["headers"] = headers
        return await self.app(scope, receive, send)
```

with:

```python
        scope.setdefault("state", {})["user"] = user
        headers = [
            (key, value)
            for key, value in scope.get("headers", [])
            if key.lower() != b"x-user-id"
        ]
        headers.append((b"x-user-id", user["id"].encode("utf-8")))
        scope["headers"] = headers
        with delete_actor(user["id"], user["username"]):
            return await self.app(scope, receive, send)
```

- [ ] **Step 7: 运行测试确认通过**

Run:

```bash
cd backend
.venv/Scripts/python.exe -m pytest tests/test_trace_api.py -v
```

Expected: PASS。

- [ ] **Step 8: 回归相关测试**

Run:

```bash
cd backend
.venv/Scripts/python.exe -m pytest tests/test_auth_api.py tests/test_admin_stats.py tests/test_spaces_api.py tests/test_migrations.py -v
```

Expected: PASS。

- [ ] **Step 9: 提交**

```bash
git add backend/src/agent_platform/trace/api.py \
  backend/src/agent_platform/app/config.py \
  backend/src/agent_platform/app/runtime.py \
  backend/src/agent_platform/api/middleware.py \
  backend/tests/test_trace_api.py
git commit -m "feat(trace): add admin conversation trace API"
```

---

### Task 8: 管理端「对话追踪」页面

**Files:**
- Create: `admin-web/src/api/traces.ts`
- Create: `admin-web/src/components/trace/ToolCallCard.tsx`
- Create: `admin-web/src/components/trace/MessageTimeline.tsx`
- Create: `admin-web/src/pages/TracesPage.tsx`
- Modify: `admin-web/src/App.tsx`
- Modify: `admin-web/src/layouts/AdminLayout.tsx`

**Interfaces:**
- Consumes: `/api/admin/traces/sessions`, `/messages`, `/summary`; `/api/admin/users`; `/api/admin/users/{id}/agents`; `/api/admin/agents`.
- Produces: 管理端页面 `/traces`，导航项「对话追踪」。

- [ ] **Step 1: 创建类型与请求函数**

Create `admin-web/src/api/traces.ts`:

```ts
import { api } from './client';

export type TraceSource = 'live' | 'archived';
export type TraceScope = 'live' | 'archived' | 'all';

export interface TraceSessionItem {
  session_id: string;
  source: TraceSource;
  user_id: string;
  agent_id: string;
  agent_name: string;
  workspace_id: string;
  name: string;
  created_at: string | null;
  updated_at: string | null;
  deleted_at: string | null;
  deleted_by_username: string | null;
  message_count: number | null;
  tool_call_count: number | null;
  tool_error_count: number | null;
  status: 'active' | 'archived';
}

export interface TraceContentBlock {
  type: string;
  id?: string;
  text?: string;
  thinking?: string;
  hint?: unknown;
  name?: string;
  input?: string;
  output?: unknown;
  state?: string;
  source?: {
    type?: string;
    media_type?: string;
    url?: string;
    name?: string;
  };
  created_at?: string;
  finished_at?: string | null;
  [key: string]: unknown;
}

export interface TraceMessage {
  id: string;
  role: 'user' | 'assistant' | 'system';
  name: string;
  content: TraceContentBlock[];
  usage?: {
    input_tokens?: number;
    output_tokens?: number;
  } | null;
  created_at?: string;
  finished_at?: string | null;
  finished_reason?: string | null;
  error?: unknown;
}

export interface TraceSessionsPage {
  items: TraceSessionItem[];
  total: number;
  page: number;
  page_size: number;
}

export interface TraceMessagesPage {
  source: TraceSource;
  session: TraceSessionItem;
  messages: TraceMessage[];
  has_more: boolean;
  next_before: string | null;
}

export interface TraceToolStat {
  name: string;
  calls: number;
  errors: number;
  total_duration_ms: number;
  max_duration_ms: number;
}

export interface TraceSummary {
  source: TraceSource;
  message_count: number;
  tool_call_count: number;
  tool_error_count: number;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  started_at: string | null;
  last_message_at: string | null;
  duration_seconds: number;
  tools: TraceToolStat[];
}

export interface TraceSessionQuery {
  user_id: string;
  agent_id?: string;
  scope: TraceScope;
  from?: string;
  to?: string;
  page: number;
  page_size: number;
}

export async function fetchTraceSessions(params: TraceSessionQuery) {
  const { data } = await api.get<TraceSessionsPage>(
    '/api/admin/traces/sessions',
    { params },
  );
  return data;
}

export async function fetchTraceMessages(
  sessionId: string,
  params: {
    user_id: string;
    agent_id?: string;
    before?: string;
    limit?: number;
  },
) {
  const { data } = await api.get<TraceMessagesPage>(
    `/api/admin/traces/sessions/${sessionId}/messages`,
    { params },
  );
  return data;
}

export async function fetchTraceSummary(
  sessionId: string,
  params: { user_id: string; agent_id?: string },
) {
  const { data } = await api.get<TraceSummary>(
    `/api/admin/traces/sessions/${sessionId}/summary`,
    { params },
  );
  return data;
}
```

- [ ] **Step 2: 实现工具调用卡片**

Create `admin-web/src/components/trace/ToolCallCard.tsx`:

```tsx
import type { CollapseProps } from 'antd';
import { Collapse, Tag, Typography } from 'antd';

import type { TraceContentBlock } from '@/api/traces';

const STATUS_COLORS: Record<string, string> = {
  success: 'green',
  finished: 'green',
  error: 'red',
  denied: 'red',
  interrupted: 'orange',
  running: 'blue',
  allowed: 'blue',
  submitted: 'blue',
  asking: 'gold',
  pending: 'default',
};

function pretty(value: unknown): string {
  if (typeof value === 'string') {
    try {
      return JSON.stringify(JSON.parse(value), null, 2);
    } catch {
      return value;
    }
  }
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

function durationMs(
  call: TraceContentBlock,
  result?: TraceContentBlock,
): number | null {
  const start = call.created_at ? Date.parse(call.created_at) : NaN;
  const endRaw = call.finished_at ?? result?.finished_at ?? null;
  const end = endRaw ? Date.parse(endRaw) : NaN;
  if (Number.isNaN(start) || Number.isNaN(end)) return null;
  return Math.max(0, end - start);
}

export function ToolCallCard({
  call,
  result,
}: {
  call: TraceContentBlock;
  result?: TraceContentBlock;
}) {
  const state = String(result?.state ?? call.state ?? 'pending');
  const ms = durationMs(call, result);
  const items: CollapseProps['items'] = [
    {
      key: 'input',
      label: '参数',
      children: (
        <pre style={{ margin: 0, whiteSpace: 'pre-wrap' }}>
          {pretty(call.input ?? '')}
        </pre>
      ),
    },
    {
      key: 'output',
      label: '输出',
      children: (
        <pre style={{ margin: 0, whiteSpace: 'pre-wrap' }}>
          {pretty(result?.output ?? '（无结果）')}
        </pre>
      ),
    },
  ];

  return (
    <div
      style={{
        border: '1px solid #f0f0f0',
        borderRadius: 8,
        padding: 12,
        margin: '8px 0',
      }}
    >
      <div
        style={{
          display: 'flex',
          gap: 8,
          alignItems: 'center',
          flexWrap: 'wrap',
        }}
      >
        <Tag color="blue">{call.name || 'tool'}</Tag>
        <Tag color={STATUS_COLORS[state] ?? 'default'}>{state}</Tag>
        {ms !== null && (
          <Typography.Text type="secondary">{ms} ms</Typography.Text>
        )}
      </div>
      <Collapse ghost size="small" items={items} style={{ marginTop: 8 }} />
    </div>
  );
}
```

- [ ] **Step 3: 实现对话时间线**

Create `admin-web/src/components/trace/MessageTimeline.tsx`:

```tsx
import { Collapse, Empty, Tag, Typography } from 'antd';

import type { TraceContentBlock, TraceMessage } from '@/api/traces';
import { ToolCallCard } from './ToolCallCard';

function formatTime(value?: string | null) {
  if (!value) return '';
  return value.replace('T', ' ').slice(0, 19);
}

export function MessageTimeline({ messages }: { messages: TraceMessage[] }) {
  if (messages.length === 0) {
    return <Empty description="暂无消息" />;
  }

  const results = new Map<string, TraceContentBlock>();
  const calls = new Set<string>();
  messages.forEach((message) => {
    message.content.forEach((block) => {
      if (block.type === 'tool_result' && block.id) {
        results.set(block.id, block);
      }
      if (block.type === 'tool_call' && block.id) {
        calls.add(block.id);
      }
    });
  });

  return (
    <div>
      {messages.map((message) => (
        <div key={message.id} style={{ marginBottom: 20 }}>
          <Typography.Text strong>
            {message.name || message.role}
          </Typography.Text>
          <Tag style={{ marginLeft: 8 }}>{message.role}</Tag>
          <Typography.Text type="secondary" style={{ marginLeft: 8 }}>
            {formatTime(message.created_at)}
          </Typography.Text>
          <div style={{ marginTop: 8 }}>
            {message.content.map((block, index) => {
              const key = block.id ?? `${message.id}-${index}`;
              if (block.type === 'text') {
                return (
                  <Typography.Paragraph
                    key={key}
                    style={{ whiteSpace: 'pre-wrap' }}
                  >
                    {block.text}
                  </Typography.Paragraph>
                );
              }
              if (block.type === 'thinking') {
                return (
                  <Collapse
                    key={key}
                    size="small"
                    ghost
                    items={[
                      {
                        key: 'thinking',
                        label: '思考过程',
                        children: (
                          <div
                            style={{
                              whiteSpace: 'pre-wrap',
                              color: '#888',
                            }}
                          >
                            {block.thinking}
                          </div>
                        ),
                      },
                    ]}
                  />
                );
              }
              if (block.type === 'tool_call') {
                return (
                  <ToolCallCard
                    key={key}
                    call={block}
                    result={block.id ? results.get(block.id) : undefined}
                  />
                );
              }
              if (block.type === 'tool_result') {
                if (block.id && calls.has(block.id)) return null;
                return (
                  <ToolCallCard
                    key={key}
                    call={{
                      type: 'tool_call',
                      name: block.name,
                      state: block.state,
                    }}
                    result={block}
                  />
                );
              }
              if (block.type === 'data') {
                return (
                  <Tag key={key}>
                    附件 {block.source?.media_type ?? ''}{' '}
                    {block.source?.name ?? ''}
                  </Tag>
                );
              }
              if (block.type === 'hint') {
                return (
                  <Collapse
                    key={key}
                    size="small"
                    ghost
                    items={[
                      {
                        key: 'hint',
                        label: '提示',
                        children: (
                          <pre style={{ whiteSpace: 'pre-wrap' }}>
                            {JSON.stringify(block.hint, null, 2)}
                          </pre>
                        ),
                      },
                    ]}
                  />
                );
              }
              return null;
            })}
          </div>
          {message.usage && (
            <Typography.Text type="secondary">
              tokens: {message.usage.input_tokens ?? 0} in /{' '}
              {message.usage.output_tokens ?? 0} out
            </Typography.Text>
          )}
          {message.error != null && (
            <Typography.Text type="danger">
              {' '}
              错误：{JSON.stringify(message.error)}
            </Typography.Text>
          )}
        </div>
      ))}
    </div>
  );
}
```

- [ ] **Step 4: 实现页面**

Create `admin-web/src/pages/TracesPage.tsx`:

```tsx
import {
  Button,
  Card,
  Col,
  DatePicker,
  Descriptions,
  Empty,
  Row,
  Select,
  Space,
  Spin,
  Table,
  Tabs,
  Tag,
  Typography,
  message,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import type { Dayjs } from 'dayjs';
import { useEffect, useMemo, useState } from 'react';

import { api, errorMessage } from '@/api/client';
import {
  fetchTraceMessages,
  fetchTraceSessions,
  fetchTraceSummary,
  type TraceMessage,
  type TraceScope,
  type TraceSessionItem,
  type TraceSummary,
} from '@/api/traces';
import { MessageTimeline } from '@/components/trace/MessageTimeline';

interface UserOption {
  id: string;
  username: string;
  display_name: string;
}

interface AgentOption {
  owner_id: string;
  agent_id: string;
  name: string;
}

type DateRange = [Dayjs | null, Dayjs | null] | null;

const { RangePicker } = DatePicker;

function formatTime(value?: string | null) {
  if (!value) return '-';
  return value.replace('T', ' ').slice(0, 19);
}

export function TracesPage() {
  const [users, setUsers] = useState<UserOption[]>([]);
  const [assigned, setAssigned] = useState<AgentOption[]>([]);
  const [allAgents, setAllAgents] = useState<AgentOption[]>([]);
  const [userId, setUserId] = useState<string>();
  const [agentId, setAgentId] = useState<string>();
  const [scope, setScope] = useState<TraceScope>('all');
  const [range, setRange] = useState<DateRange>(null);

  const [rows, setRows] = useState<TraceSessionItem[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [loadingSessions, setLoadingSessions] = useState(false);

  const [selected, setSelected] = useState<TraceSessionItem | null>(null);
  const [messages, setMessages] = useState<TraceMessage[]>([]);
  const [hasMore, setHasMore] = useState(false);
  const [nextBefore, setNextBefore] = useState<string | null>(null);
  const [summary, setSummary] = useState<TraceSummary | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);

  const loadUsers = async (query = '') => {
    try {
      const { data } = await api.get('/api/admin/users', {
        params: { query, page_size: 50 },
      });
      setUsers(data.items as UserOption[]);
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  useEffect(() => {
    void loadUsers();
    void api
      .get('/api/admin/agents')
      .then(({ data }) => setAllAgents(data.items as AgentOption[]))
      .catch((error) => message.error(errorMessage(error)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (!userId) {
      setAssigned([]);
      setAgentId(undefined);
      return;
    }
    void api
      .get(`/api/admin/users/${userId}/agents`)
      .then(({ data }) => setAssigned(data.items as AgentOption[]))
      .catch((error) => message.error(errorMessage(error)));
  }, [userId]);

  const agentNames = useMemo(() => {
    const map = new Map<string, string>();
    allAgents.forEach((agent) => map.set(agent.agent_id, agent.name));
    return map;
  }, [allAgents]);

  const agentOptions = useMemo(() => {
    const ids = new Set(assigned.map((item) => item.agent_id));
    return allAgents
      .filter((agent) => ids.has(agent.agent_id))
      .map((agent) => ({ value: agent.agent_id, label: agent.name }));
  }, [allAgents, assigned]);

  const loadSessions = async (nextPage = page) => {
    if (!userId) return;
    setLoadingSessions(true);
    try {
      const data = await fetchTraceSessions({
        user_id: userId,
        agent_id: agentId,
        scope,
        from: range?.[0]?.toISOString(),
        to: range?.[1]?.toISOString(),
        page: nextPage,
        page_size: 20,
      });
      setRows(data.items);
      setTotal(data.total);
      setPage(nextPage);
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setLoadingSessions(false);
    }
  };

  useEffect(() => {
    if (userId) void loadSessions(1);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [userId, agentId, scope, range]);

  const openSession = async (row: TraceSessionItem) => {
    setSelected(row);
    setMessages([]);
    setSummary(null);
    setHasMore(false);
    setNextBefore(null);
    setLoadingDetail(true);
    try {
      const [messagePage, summaryData] = await Promise.all([
        fetchTraceMessages(row.session_id, {
          user_id: row.user_id,
          agent_id: row.agent_id,
          limit: 20,
        }),
        fetchTraceSummary(row.session_id, {
          user_id: row.user_id,
          agent_id: row.agent_id,
        }),
      ]);
      setMessages(messagePage.messages);
      setHasMore(messagePage.has_more);
      setNextBefore(messagePage.next_before);
      setSummary(summaryData);
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setLoadingDetail(false);
    }
  };

  const loadOlder = async () => {
    if (!selected || !nextBefore) return;
    try {
      const data = await fetchTraceMessages(selected.session_id, {
        user_id: selected.user_id,
        agent_id: selected.agent_id,
        before: nextBefore,
        limit: 20,
      });
      setMessages((previous) => [...data.messages, ...previous]);
      setHasMore(data.has_more);
      setNextBefore(data.next_before);
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const columns: ColumnsType<TraceSessionItem> = [
    {
      title: '会话',
      dataIndex: 'name',
      render: (value: string, row) => value || row.session_id,
    },
    {
      title: '智能体',
      render: (_, row) =>
        agentNames.get(row.agent_id) ?? row.agent_name ?? row.agent_id,
    },
    {
      title: '来源',
      dataIndex: 'source',
      render: (value: TraceSessionItem['source']) => (
        <Tag color={value === 'archived' ? 'orange' : 'green'}>
          {value === 'archived' ? '已归档' : '在线'}
        </Tag>
      ),
    },
    {
      title: '创建时间',
      dataIndex: 'created_at',
      render: (value: string | null) => formatTime(value),
    },
    {
      title: '最后活动',
      dataIndex: 'updated_at',
      render: (value: string | null) => formatTime(value),
    },
    {
      title: '删除人',
      dataIndex: 'deleted_by_username',
      render: (value: string | null) => value ?? '-',
    },
  ];

  return (
    <Card title="对话追踪">
      <Space wrap style={{ marginBottom: 16 }}>
        <Select
          showSearch
          filterOption={false}
          placeholder="搜索用户"
          style={{ width: 220 }}
          value={userId}
          onSearch={(value) => void loadUsers(value)}
          onChange={(value) => {
            setUserId(value);
            setAgentId(undefined);
            setSelected(null);
          }}
          options={users.map((user) => ({
            value: user.id,
            label: `${user.display_name || user.username} (${user.username})`,
          }))}
        />
        <Select
          allowClear
          placeholder="全部智能体"
          style={{ width: 200 }}
          value={agentId}
          onChange={(value) => setAgentId(value)}
          options={agentOptions}
        />
        <Select
          style={{ width: 120 }}
          value={scope}
          onChange={(value) => setScope(value as TraceScope)}
          options={[
            { value: 'all', label: '全部' },
            { value: 'live', label: '在线' },
            { value: 'archived', label: '已归档' },
          ]}
        />
        <RangePicker
          value={range}
          onChange={(value) => setRange(value as DateRange)}
        />
        <Button onClick={() => void loadSessions(1)}>刷新</Button>
      </Space>

      <Row gutter={16}>
        <Col span={10}>
          <Table
            rowKey="session_id"
            size="small"
            loading={loadingSessions}
            dataSource={rows}
            columns={columns}
            pagination={{
              current: page,
              total,
              pageSize: 20,
              onChange: (next) => void loadSessions(next),
            }}
            onRow={(row) => ({
              onClick: () => void openSession(row),
            })}
          />
        </Col>
        <Col span={14}>
          {selected ? (
            <Spin spinning={loadingDetail}>
              <Tabs
                items={[
                  {
                    key: 'overview',
                    label: '概览',
                    children: summary ? (
                      <div>
                        <Descriptions
                          size="small"
                          column={2}
                          items={[
                            {
                              key: 'source',
                              label: '来源',
                              children:
                                selected.source === 'archived'
                                  ? '已归档'
                                  : '在线',
                            },
                            {
                              key: 'agent',
                              label: '智能体',
                              children:
                                agentNames.get(selected.agent_id) ??
                                selected.agent_name,
                            },
                            {
                              key: 'created',
                              label: '创建时间',
                              children: formatTime(selected.created_at),
                            },
                            {
                              key: 'updated',
                              label: '最后活动',
                              children: formatTime(selected.updated_at),
                            },
                            {
                              key: 'messages',
                              label: '消息数',
                              children: summary.message_count,
                            },
                            {
                              key: 'tools',
                              label: '工具调用',
                              children: summary.tool_call_count,
                            },
                            {
                              key: 'errors',
                              label: '工具失败',
                              children: summary.tool_error_count,
                            },
                            {
                              key: 'tokens',
                              label: 'Token',
                              children: `${summary.prompt_tokens} in / ${summary.completion_tokens} out`,
                            },
                            {
                              key: 'duration',
                              label: '时长',
                              children: `${summary.duration_seconds}s`,
                            },
                            {
                              key: 'deleted',
                              label: '删除人',
                              children:
                                selected.deleted_by_username ?? '-',
                            },
                          ]}
                        />
                        {summary.tools.length > 0 && (
                          <Table
                            style={{ marginTop: 16 }}
                            size="small"
                            rowKey="name"
                            pagination={false}
                            dataSource={summary.tools}
                            columns={[
                              { title: '工具', dataIndex: 'name' },
                              { title: '调用', dataIndex: 'calls' },
                              { title: '失败', dataIndex: 'errors' },
                              {
                                title: '总耗时(ms)',
                                dataIndex: 'total_duration_ms',
                              },
                              {
                                title: '最长(ms)',
                                dataIndex: 'max_duration_ms',
                              },
                            ]}
                          />
                        )}
                      </div>
                    ) : (
                      <Empty description="暂无统计" />
                    ),
                  },
                  {
                    key: 'messages',
                    label: '对话时间线',
                    children: (
                      <div>
                        <MessageTimeline messages={messages} />
                        {hasMore && (
                          <Button onClick={() => void loadOlder()}>
                            加载更早消息
                          </Button>
                        )}
                      </div>
                    ),
                  },
                ]}
              />
            </Spin>
          ) : (
            <Empty description="选择左侧会话查看详情" />
          )}
        </Col>
      </Row>
      <Typography.Text type="secondary">
        工具输入/输出与 thinking 默认折叠；查看对话会写入审计日志。
      </Typography.Text>
    </Card>
  );
}
```

- [ ] **Step 5: 注册路由与导航**

In `admin-web/src/App.tsx`, add import:

```tsx
import { TracesPage } from './pages/TracesPage';
```

Add route before `/audit`:

```tsx
            <Route path="/traces" element={<TracesPage />} />
```

In `admin-web/src/layouts/AdminLayout.tsx`, add `HistoryOutlined` to the icon import and the nav item:

```tsx
  HistoryOutlined,
```

```tsx
            { key: '/traces', icon: <HistoryOutlined />, label: '对话追踪' },
```

- [ ] **Step 6: 构建验证**

Run:

```bash
cd admin-web
pnpm build
```

Expected: `tsc --noEmit` 与 `vite build` 均成功，无 TypeScript 错误。

- [ ] **Step 7: 提交**

```bash
git add admin-web/src/api/traces.ts \
  admin-web/src/components/trace/ToolCallCard.tsx \
  admin-web/src/components/trace/MessageTimeline.tsx \
  admin-web/src/pages/TracesPage.tsx \
  admin-web/src/App.tsx \
  admin-web/src/layouts/AdminLayout.tsx
git commit -m "feat(admin): add conversation trace page"
```

---

### Task 9: 配置模板与全量验证

**Files:**
- Modify: `.env.example`
- Modify: `backend/.env.example`
- Modify: `docker-compose.yml`
- Test: full backend suite and admin build

**Interfaces:**
- Consumes: `conversation_archive_retention_days`, `conversation_archive_purge_interval_seconds`, `conversation_archive_purge_batch_size`.
- Produces: 部署文档化的保留期配置；全量回归通过。

- [ ] **Step 1: 更新环境变量模板**

Append to `.env.example` before the “镜像构建（可选）” section:

```dotenv
# ------------------------------------------------------------
# 对话追踪归档（管理端）
# ------------------------------------------------------------
# 已删除会话的归档保留期（天）；0 表示永久保留。
# 在线会话不受此限制。
CONVERSATION_ARCHIVE_RETENTION_DAYS=90
# 过期归档清理任务执行间隔（秒）和每批删除数量。
CONVERSATION_ARCHIVE_PURGE_INTERVAL_SECONDS=86400
CONVERSATION_ARCHIVE_PURGE_BATCH_SIZE=500
```

Append the same block to `backend/.env.example` after the sandbox network settings and before the CORS section:

```dotenv
# ------------------------------------------------------------
# 对话追踪归档（管理端）
# ------------------------------------------------------------
# 已删除会话的归档保留期（天）；0 表示永久保留。
# 在线会话不受此限制。
CONVERSATION_ARCHIVE_RETENTION_DAYS=90
CONVERSATION_ARCHIVE_PURGE_INTERVAL_SECONDS=86400
CONVERSATION_ARCHIVE_PURGE_BATCH_SIZE=500
```

- [ ] **Step 2: 更新 docker-compose backend 环境**

In `docker-compose.yml`, after `SANDBOX_NETWORK_ALLOW` under the `backend.environment` block:

```yaml
      CONVERSATION_ARCHIVE_RETENTION_DAYS: ${CONVERSATION_ARCHIVE_RETENTION_DAYS:-90}
      CONVERSATION_ARCHIVE_PURGE_INTERVAL_SECONDS: ${CONVERSATION_ARCHIVE_PURGE_INTERVAL_SECONDS:-86400}
      CONVERSATION_ARCHIVE_PURGE_BATCH_SIZE: ${CONVERSATION_ARCHIVE_PURGE_BATCH_SIZE:-500}
```

- [ ] **Step 3: 运行后端全量测试**

Run:

```bash
cd backend
.venv/Scripts/python.exe -m pytest -q
```

Expected: PASS（若既有测试与本次无关地失败，先记录失败项再继续，不要声称全绿）。

- [ ] **Step 4: 运行前端构建**

Run:

```bash
cd admin-web
pnpm build
```

Expected: 成功，无 TypeScript 错误。

- [ ] **Step 5: 提交**

```bash
git add .env.example backend/.env.example docker-compose.yml
git commit -m "docs(trace): document archive retention settings"
```

---

## Self-Review

### Spec coverage

- F1 管理端页面：Task 8。
- F2 按用户/智能体/时间筛选、在线/归档：Task 5 + Task 7 + Task 8。
- F3 完整消息与 thinking/工具/附件占位：Task 7 + Task 8。
- F4 工具调用配对、状态、耗时、失败：Task 2 + Task 8。
- F5 概览统计：Task 2 + Task 5 + Task 7 + Task 8。
- F6 删除前归档、失败不删除：Task 3 + Task 4。
- F7 保留期清理：Task 3 + Task 6 + Task 7。
- F8 平台操作时间线：**不在 Phase 1**（spec 第 16 节 Phase 2）。
- F9 `trace.view` 审计：Task 7。
- F10/F11 Langfuse：**不在 Phase 1**（spec Phase 3）。
- 归档模型/迁移：Task 1。
- 配置模板：Task 9。

### Placeholder scan

Plan 中未使用 “TBD/TODO/稍后补充/类似 Task N” 等占位；所有代码步骤都有可执行代码。

### Type consistency

- `TraceSession` / `TraceMessage` 字段在模型、迁移、ArchiveStore、TraceService、前端类型中一致。
- `ArchiveStore.archive_session` 参数顺序与 `ArchivingStorage` 调用一致。
- `TraceService.list_sessions` 返回的 `source` 为 `live|archived`，前端 `TraceSource` 一致。
- `summary` 响应使用 `started_at` / `last_message_at`，前端 `TraceSummary` 一致。
- `delete_actor` 在 `AuthMiddleware` 与 `ArchivingStorage` 之间签名一致。

### Known gaps for later phases

- 概览暂不展示模型名：spec 的 UI 描述提到“模型”，但数据模型没有模型列；Phase 2 再决定是否从 `SessionConfig` 快照。
- Phase 2：`AuditLog.session_id` 已建列，但写入 `chat.submit` / `session.*` / `space.*` / `file.*` 与 `/operations` 接口尚未实现。
- Phase 3：Langfuse OTel 导出、compose profile、跳转链接尚未实现；实现时必须保留 `LANGFUSE_ENABLED` 总开关。
