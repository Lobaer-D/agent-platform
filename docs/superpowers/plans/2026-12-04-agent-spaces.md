# 智能体空间（Agent Spaces）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把“所有用户共享一个智能体目录”改为按（用户, 智能体）划分的“空间”，一个空间下的多个会话共享文件，不同空间/用户互相隔离。

**Architecture:** 空间 ID 直接作为 `workspace_id`。平台新增 `PlatformSpace` 表与空间 API；平台侧 `SpacedLocalWorkspaceManager` 覆盖上游的工作目录推导，把目录从 `basedir/<agent_id>` 改为 `basedir/<workspace_id>`。平台创建会话时显式绑定空间；未指定时自动建临时空间。前端侧边栏改为“空间 → 会话”两级列表。

**Tech Stack:** FastAPI + SQLAlchemy(async) + Alembic + pytest；React 19 + TypeScript + TanStack Query + shadcn/radix。

## Global Constraints

- 后端运行时使用 **PyPI 安装的 agentscope 2.0.12**（`backend/.venv/Lib/site-packages/agentscope`），**不要修改 `agentscope-main/`**，它不影响运行时。
- 空间 ID 必须匹配 `^[0-9a-f]{32}$`；`space.id` 同时是 `workspace_id`。
- 不迁移旧数据：旧的 `data/workspaces/<agent_id>` 目录保留但不再挂载。
- 分支：`feat/agent-spaces`。
- 每次提交信息末尾必须有空行加：`Co-Authored-By: Claude Code <noreply@anthropic.com>`。
- 前端没有测试框架；前端任务以 `pnpm build`（含 `tsc -b`）、`pnpm lint` 和手工端到端为准。
- 后端测试命令在 `backend/` 目录下用项目虚拟环境执行：`python -m pytest ...`。

---

### Task 1: `SpacedLocalWorkspaceManager`（按 workspace_id 落盘）

**Files:**
- Create: `backend/src/agent_platform/workspace_manager.py`
- Modify: `backend/src/agent_platform/runtime.py:15,77`
- Test: `backend/tests/test_workspace_manager.py`

**Interfaces:**
- Consumes: `agentscope.app.workspace_manager.LocalWorkspaceManager`、`IsolationPolicy`；`agentscope.workspace.LocalWorkspace`。
- Produces:
  - `class SpacedLocalWorkspaceManager(LocalWorkspaceManager)`，构造参数与上游一致；
  - `async get_workspace(user_id: str, agent_id: str, session_id: str, workspace_id: str | None = None) -> LocalWorkspace`；
  - 目录规则：`workdir == os.path.join(basedir, workspace_id)`。

- [ ] **Step 1: Write the failing tests**

Create `backend/tests/test_workspace_manager.py`:

```python
import os
from pathlib import Path

from agent_platform.workspace_manager import SpacedLocalWorkspaceManager


async def test_workdir_is_keyed_by_workspace_id(tmp_path):
    manager = SpacedLocalWorkspaceManager(basedir=str(tmp_path))
    workspace_id = "a" * 32

    ws = await manager.get_workspace(
        "user-1",
        "agent-1",
        "session-1",
        workspace_id,
    )

    assert Path(ws.workdir).resolve() == (tmp_path / workspace_id).resolve()
    assert (tmp_path / workspace_id).is_dir()
    assert not (tmp_path / "agent-1").exists()
    await manager.close(workspace_id)


async def test_same_workspace_id_reuses_instance_and_isolates_dirs(tmp_path):
    manager = SpacedLocalWorkspaceManager(basedir=str(tmp_path))
    first = await manager.get_workspace("u", "agent", "s1", "b" * 32)
    again = await manager.get_workspace("u", "agent", "s2", "b" * 32)
    other = await manager.get_workspace("u", "agent", "s3", "c" * 32)

    assert first is again
    assert first is not other
    assert os.path.realpath(first.workdir) != os.path.realpath(other.workdir)
    await manager.close("b" * 32)
    await manager.close("c" * 32)


async def test_create_workspace_uses_workspace_id_directory(tmp_path):
    manager = SpacedLocalWorkspaceManager(basedir=str(tmp_path))
    ws = await manager.create_workspace("user-1", "agent-1", "session-1")

    assert Path(ws.workdir).name == ws.workspace_id
    assert Path(ws.workdir).is_dir()
    assert not (tmp_path / "agent-1").exists()
    await manager.close(ws.workspace_id)
```

- [ ] **Step 2: Run tests to verify they fail**

Run:

```bash
cd backend
python -m pytest tests/test_workspace_manager.py -v
```

Expected: FAIL with `ModuleNotFoundError: No module named 'agent_platform.workspace_manager'`.

- [ ] **Step 3: Implement the manager subclass**

Create `backend/src/agent_platform/workspace_manager.py`:

```python
"""平台使用的工作区管理器。

上游 ``LocalWorkspaceManager`` 用 ``agent_id`` 推导工作目录，导致同一
智能体的所有用户共用一个目录。平台按 ``workspace_id`` 隔离，因此这里
复制上游 2.0.12 的缓存/重建逻辑，只把工作目录改为 ``workspace_id``。

升级 agentscope 后需要对照复核本文件。
"""

import asyncio
import os
import time

from agentscope.app.workspace_manager import LocalWorkspaceManager
from agentscope.workspace import LocalWorkspace


class SpacedLocalWorkspaceManager(LocalWorkspaceManager):
    """工作目录按 ``workspace_id`` 划分的本地工作区管理器。"""

    async def get_workspace(
        self,
        user_id: str,
        agent_id: str,
        session_id: str,
        workspace_id: str | None = None,
    ) -> LocalWorkspace:
        """返回已初始化的空间工作区。

        与上游实现的唯一差异是 ``workdir`` 使用 ``workspace_id``，
        因此不同空间在磁盘上互不重叠。
        """
        if not workspace_id:
            workspace_id = await self.assign_workspace_id(
                user_id=user_id,
                agent_id=agent_id,
                session_id="",
            )

        # Phase 1: 命中缓存并收集过期项。
        async with self._lock:
            now = time.monotonic()
            expired = self._pop_expired(now)
            cached = self._cache.get(workspace_id)
            if cached is not None:
                ws, _ = cached
                self._cache[workspace_id] = (ws, now)
                hit: LocalWorkspace | None = ws
            else:
                hit = None

        # Phase 2: 在锁外并行关闭过期工作区。
        if expired:
            await asyncio.gather(
                *(self._safe_close(ws) for ws in expired),
                return_exceptions=True,
            )

        if hit is not None:
            return hit

        # Phase 3: 持锁构建，避免并发冷启动创建两个实例。
        async with self._lock:
            cached = self._cache.get(workspace_id)
            if cached is not None:
                ws, _ = cached
                self._cache[workspace_id] = (ws, time.monotonic())
                return ws

            workdir = os.path.join(self._basedir, workspace_id)
            ws = LocalWorkspace(
                workspace_id=workspace_id,
                workdir=workdir,
                default_mcps=self._default_mcps,
                skill_paths=self._skill_paths,
            )
            await ws.initialize()
            self._cache[workspace_id] = (ws, time.monotonic())
            return ws

    async def create_workspace(
        self,
        user_id: str,
        agent_id: str,
        session_id: str,
    ) -> LocalWorkspace:
        """已废弃接口的兼容实现，同样按 ``workspace_id`` 落盘。"""
        workspace_id = await self.assign_workspace_id(
            user_id=user_id,
            agent_id=agent_id,
            session_id=session_id,
        )
        workdir = os.path.join(self._basedir, workspace_id)
        os.makedirs(workdir, exist_ok=True)
        ws = LocalWorkspace(
            workspace_id=workspace_id,
            workdir=workdir,
            default_mcps=self._default_mcps,
            skill_paths=self._skill_paths,
        )
        await ws.initialize()
        async with self._lock:
            self._cache[ws.workspace_id] = (ws, time.monotonic())
        return ws
```

- [ ] **Step 4: Run tests to verify they pass**

Run:

```bash
cd backend
python -m pytest tests/test_workspace_manager.py -v
```

Expected: 3 passed.

- [ ] **Step 5: Wire it into the platform runtime**

Modify `backend/src/agent_platform/runtime.py`:

```python
from agentscope.app.workspace_manager import IsolationPolicy
from .workspace_manager import SpacedLocalWorkspaceManager
```

Replace the manager construction:

```python
        workspace_manager=SpacedLocalWorkspaceManager(
            basedir=settings.workspace_dir,
            isolation=IsolationPolicy.PER_SESSION,
        ),
```

- [ ] **Step 6: Run the backend suite**

Run:

```bash
cd backend
python -m pytest -q
```

Expected: all pass.

- [ ] **Step 7: Commit**

```bash
git add backend/src/agent_platform/workspace_manager.py \
        backend/src/agent_platform/runtime.py \
        backend/tests/test_workspace_manager.py
git commit -m "$(cat <<'EOF'
feat(spaces): key local workspace dirs by workspace_id

Co-Authored-By: Claude Code <noreply@anthropic.com>
EOF
)"
```

---

### Task 2: `PlatformSpace` model and migration

**Files:**
- Modify: `backend/src/agent_platform/models.py:1-8,30-46`
- Create: `backend/alembic/versions/a1b2c3d4e5f6_platform_spaces.py`
- Modify: `backend/tests/test_migrations.py`
- Test: `backend/tests/test_spaces_model.py`

**Interfaces:**
- Produces:
  - `class PlatformSpace(PlatformBase)` with columns `id`, `user_id`, `agent_id`, `name`, `auto_created`, `created_at`, `updated_at`.
  - Alembic table `platform_spaces`.

- [ ] **Step 1: Write the failing test**

Create `backend/tests/test_spaces_model.py`:

```python
from sqlalchemy import select

from agent_platform.models import PlatformSpace


async def test_platform_space_roundtrip(app):
    async with app.state.platform_session_factory() as session:
        space = PlatformSpace(
            id="d" * 32,
            user_id="user-1",
            agent_id="agent-1",
            name="测试空间",
            auto_created=False,
        )
        session.add(space)
        await session.commit()

        loaded = await session.scalar(
            select(PlatformSpace).where(PlatformSpace.id == "d" * 32)
        )

    assert loaded is not None
    assert loaded.name == "测试空间"
    assert loaded.auto_created is False
```

- [ ] **Step 2: Run it to verify it fails**

Run:

```bash
cd backend
python -m pytest tests/test_spaces_model.py -v
```

Expected: FAIL with `ImportError: cannot import name 'PlatformSpace'`.

- [ ] **Step 3: Add the model**

Modify `backend/src/agent_platform/models.py` imports:

```python
from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    String,
    UniqueConstraint,
)
```

Add after `AgentSettings`:

```python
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
```

- [ ] **Step 4: Add the Alembic migration**

Create `backend/alembic/versions/a1b2c3d4e5f6_platform_spaces.py`:

```python
"""platform spaces

Revision ID: a1b2c3d4e5f6
Revises: f0a1b2c3d4e5
Create Date: 2026-12-04 16:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, Sequence[str], None] = "f0a1b2c3d4e5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "platform_spaces",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("user_id", sa.String(length=255), nullable=False),
        sa.Column("agent_id", sa.String(length=255), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column(
            "auto_created",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_platform_spaces_user_id",
        "platform_spaces",
        ["user_id"],
    )
    op.create_index(
        "ix_platform_spaces_agent_id",
        "platform_spaces",
        ["agent_id"],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_platform_spaces_agent_id", "platform_spaces")
    op.drop_index("ix_platform_spaces_user_id", "platform_spaces")
    op.drop_table("platform_spaces")
```

- [ ] **Step 5: Update the migration test**

Modify `backend/tests/test_migrations.py` expected set:

```python
    assert {
        "platform_users",
        "platform_agent_assignments",
        "platform_agent_settings",
        "platform_audit_logs",
        "platform_spaces",
    } <= tables
```

- [ ] **Step 6: Run the tests**

Run:

```bash
cd backend
python -m pytest tests/test_spaces_model.py tests/test_migrations.py -v
```

Expected: pass.

- [ ] **Step 7: Commit**

```bash
git add backend/src/agent_platform/models.py \
        backend/alembic/versions/a1b2c3d4e5f6_platform_spaces.py \
        backend/tests/test_spaces_model.py \
        backend/tests/test_migrations.py
git commit -m "$(cat <<'EOF'
feat(spaces): add platform_spaces table

Co-Authored-By: Claude Code <noreply@anthropic.com>
EOF
)"
```

---

### Task 3: Space helpers and CRUD API

**Files:**
- Create: `backend/src/agent_platform/spaces.py`
- Create: `backend/src/agent_platform/routers/spaces.py`
- Modify: `backend/src/agent_platform/runtime.py`（注册 router）
- Test: `backend/tests/test_spaces_api.py`

**Interfaces:**
- Produces:
  - `is_valid_space_id(space_id: str) -> bool`
  - `space_dir(settings: Settings, space_id: str) -> Path`
  - `has_user_files(settings: Settings, space_id: str) -> bool`
  - `async remove_space_dir(manager, settings: Settings, space_id: str) -> None`
  - HTTP API：
    - `GET /api/agents/{agent_id}/spaces`
    - `POST /api/agents/{agent_id}/spaces` → 201
    - `PATCH /api/agents/{agent_id}/spaces/{space_id}` → 200
    - `DELETE /api/agents/{agent_id}/spaces/{space_id}` → 204

- [ ] **Step 1: Write the failing API tests**

Create `backend/tests/test_spaces_api.py`:

```python
from agent_platform.models import PlatformSpace
from agent_platform.spaces import space_dir
from tests.test_admin_agents import _seed_credential
from tests.test_admin_users import _admin_id, _seed_agent
from tests.test_auth_api import auth, login


async def _setup(client, app, username: str = "bob"):
    """Seed an admin-owned agent bound to a fresh user."""
    admin_token = await login(client)
    admin_id = await _admin_id(app)
    agent_id = await _seed_agent(app, admin_id, "Spaces")
    credential_id = await _seed_credential(app, admin_id)

    bound = await client.put(
        f"/api/admin/agents/{agent_id}/model?owner_id={admin_id}",
        headers=auth(admin_token),
        json={
            "type": "openai_credential",
            "credential_id": credential_id,
            "model": "gpt-4o-mini",
            "model_class": "",
            "parameters": {},
        },
    )
    assert bound.status_code == 200, bound.text

    created = await client.post(
        "/api/admin/users",
        headers=auth(admin_token),
        json={"username": username, "password": f"{username}123"},
    )
    assert created.status_code == 201, created.text
    user_id = created.json()["id"]

    assigned = await client.put(
        f"/api/admin/users/{user_id}/agents",
        headers=auth(admin_token),
        json={"agents": [{"owner_id": admin_id, "agent_id": agent_id}]},
    )
    assert assigned.status_code == 200, assigned.text

    user_token = await login(client, username, f"{username}123")
    return admin_token, user_token, user_id, agent_id


async def test_create_list_rename_delete_space(client, app):
    _, token, _, agent_id = await _setup(client, app)

    created = await client.post(
        f"/api/agents/{agent_id}/spaces",
        headers=auth(token),
        json={"name": "项目 A"},
    )
    assert created.status_code == 201, created.text
    space = created.json()
    assert space["name"] == "项目 A"
    assert space["session_count"] == 0
    assert space["auto_created"] is False

    listed = await client.get(
        f"/api/agents/{agent_id}/spaces",
        headers=auth(token),
    )
    assert listed.status_code == 200, listed.text
    assert [s["id"] for s in listed.json()["items"]] == [space["id"]]

    renamed = await client.patch(
        f"/api/agents/{agent_id}/spaces/{space['id']}",
        headers=auth(token),
        json={"name": "项目 B"},
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name"] == "项目 B"

    deleted = await client.delete(
        f"/api/agents/{agent_id}/spaces/{space['id']}",
        headers=auth(token),
    )
    assert deleted.status_code == 204, deleted.text

    listed = await client.get(
        f"/api/agents/{agent_id}/spaces",
        headers=auth(token),
    )
    assert listed.json()["items"] == []


async def test_delete_space_with_files_is_rejected(client, app):
    _, token, _, agent_id = await _setup(client, app)
    space = (
        await client.post(
            f"/api/agents/{agent_id}/spaces",
            headers=auth(token),
            json={"name": "有文件"},
        )
    ).json()

    root = space_dir(app.state.settings, space["id"])
    root.mkdir(parents=True)
    (root / "notes.txt").write_text("hello", encoding="utf-8")

    deleted = await client.delete(
        f"/api/agents/{agent_id}/spaces/{space['id']}",
        headers=auth(token),
    )
    assert deleted.status_code == 409, deleted.text
    assert "文件" in deleted.json()["detail"]


async def test_auto_created_empty_space_is_cleaned_on_list(client, app):
    _, token, user_id, agent_id = await _setup(client, app)
    async with app.state.platform_session_factory() as session:
        session.add(
            PlatformSpace(
                id="e" * 32,
                user_id=user_id,
                agent_id=agent_id,
                name="临时空间",
                auto_created=True,
            )
        )
        await session.commit()

    listed = await client.get(
        f"/api/agents/{agent_id}/spaces",
        headers=auth(token),
    )
    assert listed.status_code == 200, listed.text
    assert listed.json()["items"] == []

    async with app.state.platform_session_factory() as session:
        assert await session.get(PlatformSpace, "e" * 32) is None


async def test_space_id_is_not_accessible_by_another_user(client, app):
    _, bob_token, _, agent_id = await _setup(client, app, "bob")
    space = (
        await client.post(
            f"/api/agents/{agent_id}/spaces",
            headers=auth(bob_token),
            json={"name": "bob 的空间"},
        )
    ).json()

    carol_token, _, _ = await _add_user(client, app, "carol", agent_id)
    denied = await client.patch(
        f"/api/agents/{agent_id}/spaces/{space['id']}",
        headers=auth(carol_token),
        json={"name": "偷改"},
    )
    assert denied.status_code == 404, denied.text


async def _add_user(client, app, username: str, agent_id: str):
    admin_token = await login(client)
    admin_id = await _admin_id(app)
    created = await client.post(
        "/api/admin/users",
        headers=auth(admin_token),
        json={"username": username, "password": f"{username}123"},
    )
    user_id = created.json()["id"]
    await client.put(
        f"/api/admin/users/{user_id}/agents",
        headers=auth(admin_token),
        json={"agents": [{"owner_id": admin_id, "agent_id": agent_id}]},
    )
    return await login(client, username, f"{username}123"), user_id, agent_id
```

- [ ] **Step 2: Run tests to verify they fail**

Run:

```bash
cd backend
python -m pytest tests/test_spaces_api.py -v
```

Expected: FAIL with `ModuleNotFoundError: No module named 'agent_platform.spaces'`.

- [ ] **Step 3: Implement helpers**

Create `backend/src/agent_platform/spaces.py`:

```python
"""空间目录与所有权相关的共享工具。"""

import re
import shutil
from pathlib import Path

from .config import Settings

#: 空间 ID 同时是 ``workspace_id``，必须能安全用作目录名。
SPACE_ID_RE = re.compile(r"^[0-9a-f]{32}$")

#: 工作区内部目录，不算“用户文件”。
_INTERNAL_ROOTS = {"skills", "sessions", "data", ".mcp"}


def is_valid_space_id(space_id: str) -> bool:
    """Whether ``space_id`` is safe to use as a workspace directory."""
    return bool(SPACE_ID_RE.fullmatch(space_id))


def space_dir(settings: Settings, space_id: str) -> Path:
    """Absolute path of a space's workspace directory."""
    if not is_valid_space_id(space_id):
        raise ValueError(f"Invalid space id: {space_id!r}")
    return Path(settings.workspace_dir).resolve() / space_id


def has_user_files(settings: Settings, space_id: str) -> bool:
    """Whether the space root holds anything outside system directories."""
    root = space_dir(settings, space_id)
    if not root.is_dir():
        return False
    for entry in root.iterdir():
        if entry.name in _INTERNAL_ROOTS:
            continue
        if entry.name.startswith(".skill-staging-"):
            continue
        return True
    return False


async def remove_space_dir(manager, settings: Settings, space_id: str) -> None:
    """Close any cached workspace and delete its directory."""
    await manager.close(space_id)
    shutil.rmtree(space_dir(settings, space_id), ignore_errors=True)
```

- [ ] **Step 4: Implement the router**

Create `backend/src/agent_platform/routers/spaces.py`:

```python
"""用户侧的“空间”管理接口。"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import get_current_user
from ..db import get_session
from ..models import AgentAssignment, PlatformSpace
from ..spaces import has_user_files, remove_space_dir

router = APIRouter(prefix="/api/agents", tags=["spaces"])


class SpaceIn(BaseModel):
    name: str = Field(default="", max_length=128)


class SpaceRenameIn(BaseModel):
    name: str = Field(min_length=1, max_length=128)


async def _require_assignment(
    session: AsyncSession,
    user_id: str,
    agent_id: str,
) -> AgentAssignment:
    assignment = await session.scalar(
        select(AgentAssignment).where(
            AgentAssignment.user_id == user_id,
            AgentAssignment.agent_id == agent_id,
        )
    )
    if assignment is None:
        raise HTTPException(status_code=404, detail="智能体不存在")
    return assignment


async def _owned_space(
    session: AsyncSession,
    user_id: str,
    agent_id: str,
    space_id: str,
) -> PlatformSpace:
    space = await session.get(PlatformSpace, space_id)
    if (
        space is None
        or space.user_id != user_id
        or space.agent_id != agent_id
    ):
        raise HTTPException(status_code=404, detail="空间不存在")
    return space


def _space_out(space: PlatformSpace, count: int, last_active) -> dict:
    return {
        "id": space.id,
        "name": space.name,
        "auto_created": space.auto_created,
        "session_count": count,
        "last_active_at": last_active.isoformat(),
    }


def _session_stats(records) -> dict[str, tuple[int, object]]:
    stats: dict[str, tuple[int, object]] = {}
    for record in records:
        workspace_id = record.config.workspace_id
        if not workspace_id:
            continue
        count, last = stats.get(workspace_id, (0, record.updated_at))
        stats[workspace_id] = (count + 1, max(last, record.updated_at))
    return stats


@router.get("/{agent_id}/spaces")
async def list_spaces(
    agent_id: str,
    request: Request,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    await _require_assignment(session, user["id"], agent_id)
    stats = _session_stats(
        await request.app.state.storage.list_sessions(user["id"], agent_id)
    )
    spaces = (
        await session.execute(
            select(PlatformSpace)
            .where(
                PlatformSpace.user_id == user["id"],
                PlatformSpace.agent_id == agent_id,
            )
            .order_by(PlatformSpace.updated_at.desc())
        )
    ).scalars().all()

    changed = False
    items: list[dict] = []
    for space in spaces:
        count, last = stats.get(space.id, (0, space.updated_at))
        if (
            space.auto_created
            and count == 0
            and not has_user_files(request.app.state.settings, space.id)
        ):
            await remove_space_dir(
                request.app.state.workspace_manager,
                request.app.state.settings,
                space.id,
            )
            await session.delete(space)
            changed = True
            continue
        items.append(_space_out(space, count, last))
    if changed:
        await session.commit()
    return {"items": items}


@router.post("/{agent_id}/spaces", status_code=201)
async def create_space(
    agent_id: str,
    body: SpaceIn,
    request: Request,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    await _require_assignment(session, user["id"], agent_id)
    space = PlatformSpace(
        id=uuid.uuid4().hex,
        user_id=user["id"],
        agent_id=agent_id,
        name=body.name.strip() or "新空间",
        auto_created=False,
    )
    session.add(space)
    await session.commit()
    return _space_out(space, 0, space.updated_at)


@router.patch("/{agent_id}/spaces/{space_id}")
async def rename_space(
    agent_id: str,
    space_id: str,
    body: SpaceRenameIn,
    request: Request,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    await _require_assignment(session, user["id"], agent_id)
    space = await _owned_space(session, user["id"], agent_id, space_id)
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="空间名称不能为空。")
    space.name = name
    space.auto_created = False
    await session.commit()
    stats = _session_stats(
        await request.app.state.storage.list_sessions(user["id"], agent_id)
    )
    count, last = stats.get(space.id, (0, space.updated_at))
    return _space_out(space, count, last)


@router.delete("/{agent_id}/spaces/{space_id}", status_code=204)
async def delete_space(
    agent_id: str,
    space_id: str,
    request: Request,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    await _require_assignment(session, user["id"], agent_id)
    space = await _owned_space(session, user["id"], agent_id, space_id)
    stats = _session_stats(
        await request.app.state.storage.list_sessions(user["id"], agent_id)
    )
    if stats.get(space.id, (0, None))[0] > 0:
        raise HTTPException(
            status_code=409,
            detail="空间下还有会话，请先删除会话。",
        )
    if has_user_files(request.app.state.settings, space.id):
        raise HTTPException(
            status_code=409,
            detail="空间下还有文件，请先清理文件。",
        )
    await remove_space_dir(
        request.app.state.workspace_manager,
        request.app.state.settings,
        space.id,
    )
    await session.delete(space)
    await session.commit()
    return None
```

- [ ] **Step 5: Register the router**

Modify `backend/src/agent_platform/runtime.py`:

```python
from .routers.spaces import router as spaces_router
```

and add after `app.include_router(user_agents_router)`:

```python
    app.include_router(spaces_router)
```

- [ ] **Step 6: Run the tests**

Run:

```bash
cd backend
python -m pytest tests/test_spaces_api.py -v
```

Expected: pass.

- [ ] **Step 7: Commit**

```bash
git add backend/src/agent_platform/spaces.py \
        backend/src/agent_platform/routers/spaces.py \
        backend/src/agent_platform/runtime.py \
        backend/tests/test_spaces_api.py
git commit -m "$(cat <<'EOF'
feat(spaces): add space CRUD API

Co-Authored-By: Claude Code <noreply@anthropic.com>
EOF
)"
```

---

### Task 4: Bind sessions to spaces

**Files:**
- Modify: `backend/src/agent_platform/routers/user_agents.py:1-20,208-297`
- Test: `backend/tests/test_spaces_api.py`（追加）

**Interfaces:**
- Consumes: `PlatformSpace`、`SPACE_ID_RE`（通过 `is_valid_space_id` 不直接使用）、`space_dir`。
- Produces:
  - `POST /api/agents/{agent_id}/sessions` 接受 `{"space_id": "<32 hex>"}` 或空 body；
  - 响应：`{"session_id": str, "space_id": str, "warnings": list[str]}`；
  - 未传 `space_id` 时创建 `auto_created=True` 的临时空间。

- [ ] **Step 1: Add failing session tests**

Append to `backend/tests/test_spaces_api.py`:

```python
async def _create_session(client, token, agent_id, space_id=None):
    body = {} if space_id is None else {"space_id": space_id}
    return await client.post(
        f"/api/agents/{agent_id}/sessions",
        headers=auth(token),
        json=body,
    )


async def test_create_session_in_explicit_space(client, app):
    _, token, user_id, agent_id = await _setup(client, app)
    space = (
        await client.post(
            f"/api/agents/{agent_id}/spaces",
            headers=auth(token),
            json={"name": "项目"},
        )
    ).json()

    created = await _create_session(client, token, agent_id, space["id"])
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["space_id"] == space["id"]

    records = await app.state.storage.list_sessions(user_id, agent_id)
    record = next(r for r in records if r.id == body["session_id"])
    assert record.config.workspace_id == space["id"]
    assert space_dir(app.state.settings, space["id"]).is_dir()


async def test_create_session_without_space_makes_temporary_space(client, app):
    _, token, user_id, agent_id = await _setup(client, app)

    created = await _create_session(client, token, agent_id)
    assert created.status_code == 201, created.text
    space_id = created.json()["space_id"]

    async with app.state.platform_session_factory() as session:
        space = await session.get(PlatformSpace, space_id)
    assert space is not None
    assert space.auto_created is True
    assert space.user_id == user_id
    assert space.agent_id == agent_id


async def test_cannot_create_session_in_another_users_space(client, app):
    _, bob_token, _, agent_id = await _setup(client, app, "bob")
    space = (
        await client.post(
            f"/api/agents/{agent_id}/spaces",
            headers=auth(bob_token),
            json={"name": "bob"},
        )
    ).json()

    carol_token, _, _ = await _add_user(client, app, "carol", agent_id)
    denied = await _create_session(client, carol_token, agent_id, space["id"])
    assert denied.status_code == 404, denied.text
```

- [ ] **Step 2: Run to verify they fail**

Run:

```bash
cd backend
python -m pytest tests/test_spaces_api.py -k "session" -v
```

Expected: FAIL because the endpoint ignores `space_id` and returns the old
`workspace_id`/`warnings` shape.

- [ ] **Step 3: Implement space resolution in session creation**

Modify `backend/src/agent_platform/routers/user_agents.py`.

Add imports:

```python
import uuid
from datetime import datetime

from pydantic import BaseModel
```

```python
from ..models import AgentAssignment, AgentSettings, PlatformSpace
```

Add before the route:

```python
class CreateAgentSessionIn(BaseModel):
    """Optional body for session creation."""

    space_id: str | None = None


def _temporary_space(user_id: str, agent_id: str) -> PlatformSpace:
    return PlatformSpace(
        id=uuid.uuid4().hex,
        user_id=user_id,
        agent_id=agent_id,
        name=f"临时空间 {datetime.now():%m-%d %H:%M}",
        auto_created=True,
    )
```

Change the route signature:

```python
async def create_agent_session(
    agent_id: str,
    request: Request,
    body: CreateAgentSessionIn | None = None,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
```

Replace the `manager.assign_workspace_id` block:

```python
    if body is not None and body.space_id:
        space = await session.get(PlatformSpace, body.space_id)
        if (
            space is None
            or space.user_id != user["id"]
            or space.agent_id != agent_id
        ):
            raise HTTPException(status_code=404, detail="空间不存在")
    else:
        space = _temporary_space(user["id"], agent_id)
        session.add(space)
        await session.commit()

    workspace_id = space.id
```

Remove the now-unused `manager` variable if nothing else uses it.

Update the return value:

```python
    return {
        "session_id": record.id,
        "space_id": space.id,
        "warnings": warnings,
    }
```

- [ ] **Step 4: Run the tests**

Run:

```bash
cd backend
python -m pytest tests/test_spaces_api.py -v
```

Expected: all pass.

- [ ] **Step 5: Run the full backend suite**

Run:

```bash
cd backend
python -m pytest -q
```

Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add backend/src/agent_platform/routers/user_agents.py \
        backend/tests/test_spaces_api.py
git commit -m "$(cat <<'EOF'
feat(spaces): bind platform sessions to spaces

Co-Authored-By: Claude Code <noreply@anthropic.com>
EOF
)"
```

---

### Task 5: Frontend API, hook, and i18n

**Files:**
- Modify: `user-web/src/api/platform.ts`
- Create: `user-web/src/hooks/useSpaces.ts`
- Modify: `user-web/src/i18n/locales/zh.json`、`en.json`
- Test: `cd user-web && pnpm build`

**Interfaces:**
- Produces:
  - `interface Space { id; name; auto_created; session_count; last_active_at }`
  - `listSpaces(agentId): Promise<Space[]>`
  - `createSpace(agentId, name?): Promise<Space>`
  - `renameSpace(agentId, spaceId, name): Promise<Space>`
  - `deleteSpace(agentId, spaceId): Promise<void>`
  - `createPlatformSession(agentId, spaceId?): Promise<{session_id; space_id; warnings}>`
  - `useSpaces(agentId: string | null)` returning `{ spaces, loading, error, refetch, create, rename, remove }`.

- [ ] **Step 1: Extend the API module**

Modify `user-web/src/api/platform.ts`:

```ts
export interface Space {
	id: string;
	name: string;
	auto_created: boolean;
	session_count: number;
	last_active_at: string;
}

export async function listSpaces(agentId: string): Promise<Space[]> {
	const response = await client.get<{ items: Space[] }>(
		`/api/agents/${encodeURIComponent(agentId)}/spaces`,
	);
	return response.items;
}

export async function createSpace(agentId: string, name?: string): Promise<Space> {
	return client.post(`/api/agents/${encodeURIComponent(agentId)}/spaces`, name ? { name } : {});
}

export async function renameSpace(
	agentId: string,
	spaceId: string,
	name: string,
): Promise<Space> {
	return client.patch(
		`/api/agents/${encodeURIComponent(agentId)}/spaces/${spaceId}`,
		{ name },
	);
}

export async function deleteSpace(agentId: string, spaceId: string): Promise<void> {
	await client.delete(`/api/agents/${encodeURIComponent(agentId)}/spaces/${spaceId}`);
}

/**
 * Create a session pre-configured by the admin preset. When `spaceId` is
 * omitted the backend creates a temporary space for this session.
 */
export async function createPlatformSession(
	agentId: string,
	spaceId?: string,
): Promise<{ session_id: string; space_id: string; warnings: string[] }> {
	return client.post(
		`/api/agents/${encodeURIComponent(agentId)}/sessions`,
		spaceId ? { space_id: spaceId } : {},
	);
}
```

- [ ] **Step 2: Create the hook**

Create `user-web/src/hooks/useSpaces.ts`:

```ts
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback } from 'react';

import { createSpace, deleteSpace, listSpaces, renameSpace, type Space } from '@/api/platform';

const NO_SPACES: Space[] = [];
const SPACES_KEY = ['spaces'];

export function useSpaces(agentId: string | null) {
	const queryClient = useQueryClient();

	const {
		data,
		isPending,
		error,
		refetch: runRefetch,
	} = useQuery({
		queryKey: [...SPACES_KEY, agentId],
		queryFn: () => listSpaces(agentId as string),
		enabled: agentId !== null,
		staleTime: 0,
	});

	const invalidate = useCallback(
		() => queryClient.invalidateQueries({ queryKey: SPACES_KEY }),
		[queryClient],
	);

	const refetch = useCallback(async (): Promise<Space[]> => {
		const result = await runRefetch();
		return result.data ?? NO_SPACES;
	}, [runRefetch]);

	const create = useCallback(
		async (name?: string) => {
			if (!agentId) throw new Error('No agent selected');
			const space = await createSpace(agentId, name);
			await invalidate();
			return space;
		},
		[agentId, invalidate],
	);

	const rename = useCallback(
		async (spaceId: string, name: string) => {
			if (!agentId) throw new Error('No agent selected');
			const space = await renameSpace(agentId, spaceId, name);
			await invalidate();
			return space;
		},
		[agentId, invalidate],
	);

	const remove = useCallback(
		async (spaceId: string) => {
			if (!agentId) throw new Error('No agent selected');
			await deleteSpace(agentId, spaceId);
			await invalidate();
		},
		[agentId, invalidate],
	);

	return {
		spaces: data ?? NO_SPACES,
		loading: agentId !== null && isPending,
		error: error as Error | null,
		refetch,
		create,
		rename,
		remove,
	};
}
```

- [ ] **Step 3: Add i18n keys**

In `user-web/src/i18n/locales/zh.json`, inside the `"chat"` object add:

```json
"space": {
  "label": "空间",
  "newSpace": "新建空间",
  "newSession": "新建会话",
  "defaultName": "新空间",
  "legacy": "历史会话",
  "empty": "还没有空间",
  "deleteTitle": "删除空间",
  "deleteDescription": "空间「{{name}}」将被删除，且不可恢复。",
  "renameTitle": "重命名空间",
  "renameDescription": "输入新的空间名称。",
  "nameLabel": "空间名称",
  "namePlaceholder": "例如：河北项目"
}
```

In `en.json`, add the same block with English text:

```json
"space": {
  "label": "Spaces",
  "newSpace": "New space",
  "newSession": "New session",
  "defaultName": "New space",
  "legacy": "Previous sessions",
  "empty": "No spaces yet",
  "deleteTitle": "Delete space",
  "deleteDescription": "Space \"{{name}}\" will be deleted permanently.",
  "renameTitle": "Rename space",
  "renameDescription": "Enter a new space name.",
  "nameLabel": "Space name",
  "namePlaceholder": "e.g. Hebei project"
}
```

- [ ] **Step 4: Typecheck**

Run:

```bash
cd user-web
pnpm build
```

Expected: build succeeds.

- [ ] **Step 5: Commit**

```bash
git add user-web/src/api/platform.ts \
        user-web/src/hooks/useSpaces.ts \
        user-web/src/i18n/locales/zh.json \
        user-web/src/i18n/locales/en.json
git commit -m "$(cat <<'EOF'
feat(spaces): add space API client and query hook

Co-Authored-By: Claude Code <noreply@anthropic.com>
EOF
)"
```

---

### Task 6: Extract `SessionRow` from the chat sidebar

**Files:**
- Create: `user-web/src/components/session/SessionRow.tsx`
- Modify: `user-web/src/pages/chat/index.tsx`
- Test: `cd user-web && pnpm build`

**Interfaces:**
- Produces:
  - `function SessionRow(props: { session: SessionRecord; active: boolean; showSourceIcon: boolean; badgeText: string; onOpen: () => void; onRename: () => void; onDelete: () => void })`
- Consumes: existing `SessionRecord`、`SidebarMenuItem`、`DropdownMenu`、`SOURCE_ICON`。

- [ ] **Step 1: Create the component**

Create `user-web/src/components/session/SessionRow.tsx`:

```tsx
import {
	BotMessageSquare,
	Cable,
	CalendarClock,
	Ellipsis,
	Pencil,
	Trash2,
	Users,
	type LucideIcon,
} from 'lucide-react';

import type { SessionRecord, SessionSourceKind } from '@/api';
import {
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuItem,
	DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import {
	SidebarMenuAction,
	SidebarMenuBadge,
	SidebarMenuButton,
	SidebarMenuItem,
} from '@/components/ui/sidebar';
import { useTranslation } from '@/i18n/useI18n';

const SOURCE_ICON: Record<SessionSourceKind, LucideIcon> = {
	user: BotMessageSquare,
	schedule: CalendarClock,
	channel: Cable,
	team: Users,
};

interface Props {
	session: SessionRecord;
	active: boolean;
	showSourceIcon: boolean;
	badgeText: string;
	onOpen: () => void;
	onRename: () => void;
	onDelete: () => void;
}

export function SessionRow({
	session,
	active,
	showSourceIcon,
	badgeText,
	onOpen,
	onRename,
	onDelete,
}: Props) {
	const { t } = useTranslation();
	const SourceIcon = SOURCE_ICON[session.origin.type] ?? BotMessageSquare;

	return (
		<SidebarMenuItem>
			<SidebarMenuButton
				className="text-muted-foreground hover:text-foreground group-has-data-[sidebar=menu-action]/menu-item:pr-16"
				isActive={active}
				onClick={onOpen}
			>
				{showSourceIcon && <SourceIcon />}
				<span className="truncate">{session.config.name || session.id}</span>
			</SidebarMenuButton>
			<SidebarMenuBadge className="max-md:hidden group-hover/menu-item:hidden group-has-focus-visible/menu-item:hidden group-has-data-[state=open]/menu-item:hidden text-text-tertiary! font-mono">
				{badgeText}
			</SidebarMenuBadge>
			<DropdownMenu>
				<DropdownMenuTrigger asChild>
					<SidebarMenuAction className="md:opacity-0 group-hover/menu-item:opacity-100 group-has-focus-visible/menu-item:opacity-100 aria-expanded:opacity-100 peer-data-active/menu-button:text-sidebar-accent-foreground">
						<Ellipsis />
					</SidebarMenuAction>
				</DropdownMenuTrigger>
				<DropdownMenuContent className="w-auto" side="right" align="start">
					<DropdownMenuItem onClick={onRename}>
						<Pencil />
						{t('session-menu.rename')}
					</DropdownMenuItem>
					<DropdownMenuItem variant="destructive" onClick={onDelete}>
						<Trash2 />
						{t('session-menu.delete')}
					</DropdownMenuItem>
				</DropdownMenuContent>
			</DropdownMenu>
		</SidebarMenuItem>
	);
}
```

- [ ] **Step 2: Replace the duplicated rows in the chat page**

In `user-web/src/pages/chat/index.tsx`:

1. Remove the `SOURCE_ICON` const and the now-unused lucide imports
   (`BotMessageSquare`, `Cable`, `CalendarClock`, `Ellipsis`, `Pencil`,
   `Trash2`, `Users`, `type LucideIcon` — keep icons still used elsewhere).
2. Import `SessionRow`:

```ts
import { SessionRow } from '@/components/session/SessionRow';
```

3. Remove imports that become unused after this refactor (`isToday` and the
   icon imports no longer referenced; keep `format`, the rows still use it).
   `pnpm lint` will report any that were missed.

4. Replace each `todaySessions.map(...)` and `earlierSessions.map(...)` body
   with:

```tsx
{todaySessions.map((view) => (
	<SessionRow
		key={view.session.id}
		session={view.session}
		active={urlSessionId === view.session.id}
		showSourceIcon={showSourceIcons}
		badgeText={format(new Date(view.session.created_at), 'HH:mm')}
		onOpen={() => {
			navigate(`/chat/${urlAgentId}/${view.session.id}`);
			setOpenMobile(false);
		}}
		onRename={() => {
			setRenameSession(view.session);
			setRenameOpen(true);
		}}
		onDelete={() => requestDeleteSession(view.session)}
	/>
))}
```

and for earlier sessions use `badgeText={format(new Date(view.session.created_at), 'MMM dd')}`.

- [ ] **Step 3: Typecheck and lint**

Run:

```bash
cd user-web
pnpm build
pnpm lint
```

Expected: both succeed.

- [ ] **Step 4: Commit**

```bash
git add user-web/src/components/session/SessionRow.tsx \
        user-web/src/pages/chat/index.tsx
git commit -m "$(cat <<'EOF'
refactor(chat): extract session sidebar row

Co-Authored-By: Claude Code <noreply@anthropic.com>
EOF
)"
```

---

### Task 7: Space name dialog and `SpaceList` component

**Files:**
- Create: `user-web/src/components/dialog/SpaceNameDialog.tsx`
- Create: `user-web/src/components/space/SpaceList.tsx`
- Test: `cd user-web && pnpm build`

**Interfaces:**
- Produces:
  - `SpaceNameDialog({ open, onOpenChange, title, description, label, placeholder, currentName, onConfirm })`
  - `SpaceList({ spaces, sessions, activeSessionId, selectedSpaceId, onSelectSpace, onOpenSession, onNewSession, onRenameSpace, onDeleteSpace, onRenameSession, onDeleteSession, showSourceIcons })`

- [ ] **Step 1: Create `SpaceNameDialog`**

Create `user-web/src/components/dialog/SpaceNameDialog.tsx`:

```tsx
import { useEffect, useState } from 'react';

import { Button } from '@/components/ui/button';
import {
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
} from '@/components/ui/dialog';
import { Field, FieldGroup, FieldLabel } from '@/components/ui/field';
import { Input } from '@/components/ui/input';
import { useTranslation } from '@/i18n/useI18n';

interface Props {
	open: boolean;
	onOpenChange: (open: boolean) => void;
	title: string;
	description: string;
	label: string;
	placeholder: string;
	currentName: string;
	onConfirm: (name: string) => Promise<void>;
}

export function SpaceNameDialog({
	open,
	onOpenChange,
	title,
	description,
	label,
	placeholder,
	currentName,
	onConfirm,
}: Props) {
	const { t } = useTranslation();
	const [name, setName] = useState(currentName);
	const [loading, setLoading] = useState(false);

	useEffect(() => {
		if (open) setName(currentName);
	}, [open, currentName]);

	const handleConfirm = async () => {
		if (!name.trim()) return;
		setLoading(true);
		try {
			await onConfirm(name.trim());
			onOpenChange(false);
		} finally {
			setLoading(false);
		}
	};

	return (
		<Dialog open={open} onOpenChange={onOpenChange}>
			<DialogContent>
				<DialogHeader>
					<DialogTitle>{title}</DialogTitle>
					<DialogDescription>{description}</DialogDescription>
				</DialogHeader>
				<FieldGroup>
					<Field>
						<FieldLabel>{label}</FieldLabel>
						<Input
							value={name}
							onChange={(e) => setName(e.target.value)}
							placeholder={placeholder}
							onKeyDown={(e) => {
								if (e.key === 'Enter') handleConfirm();
							}}
						/>
					</Field>
				</FieldGroup>
				<DialogFooter>
					<Button variant="outline" onClick={() => onOpenChange(false)}>
						{t('common.cancel')}
					</Button>
					<Button onClick={handleConfirm} disabled={loading || !name.trim()}>
						{t('common.confirm')}
					</Button>
				</DialogFooter>
			</DialogContent>
		</Dialog>
	);
}
```

If `common.cancel` / `common.confirm` do not exist in the locale files, use
the existing keys found in `RenameSessionDialog` (`dialog-session-rename.*`)
instead.

- [ ] **Step 2: Create `SpaceList`**

Create `user-web/src/components/space/SpaceList.tsx`:

```tsx
import { format } from 'date-fns';
import { ChevronRight, Ellipsis, Pencil, Plus, Trash2 } from 'lucide-react';
import { useState } from 'react';

import type { SessionRecord, SessionView } from '@/api';
import type { Space } from '@/api/platform';
import { SessionRow } from '@/components/session/SessionRow';
import {
	Collapsible,
	CollapsibleContent,
	CollapsibleTrigger,
} from '@/components/ui/collapsible';
import {
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuItem,
	DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import {
	SidebarMenu,
	SidebarMenuAction,
	SidebarMenuBadge,
	SidebarMenuButton,
	SidebarMenuItem,
} from '@/components/ui/sidebar';
import { useTranslation } from '@/i18n/useI18n';

interface Props {
	spaces: Space[];
	sessions: SessionView[];
	activeSessionId: string | null;
	selectedSpaceId: string | null;
	showSourceIcons: boolean;
	onSelectSpace: (spaceId: string) => void;
	onOpenSession: (session: SessionRecord) => void;
	onNewSession: (spaceId: string) => void;
	onRenameSpace: (space: Space) => void;
	onDeleteSpace: (space: Space) => void;
	onRenameSession: (session: SessionRecord) => void;
	onDeleteSession: (session: SessionRecord) => void;
}

function groupSessions(spaces: Space[], sessions: SessionView[]) {
	const known = new Set(spaces.map((space) => space.id));
	const bySpace = new Map<string, SessionView[]>();
	const legacy: SessionView[] = [];
	for (const view of sessions) {
		const workspaceId = view.session.config.workspace_id;
		if (workspaceId && known.has(workspaceId)) {
			const list = bySpace.get(workspaceId) ?? [];
			list.push(view);
			bySpace.set(workspaceId, list);
		} else {
			legacy.push(view);
		}
	}
	return { bySpace, legacy };
}

export function SpaceList({
	spaces,
	sessions,
	activeSessionId,
	selectedSpaceId,
	showSourceIcons,
	onSelectSpace,
	onOpenSession,
	onNewSession,
	onRenameSpace,
	onDeleteSpace,
	onRenameSession,
	onDeleteSession,
}: Props) {
	const { t } = useTranslation();
	const [openIds, setOpenIds] = useState<Record<string, boolean>>({});
	const { bySpace, legacy } = groupSessions(spaces, sessions);

	return (
		<>
			{spaces.map((space) => {
				const open = openIds[space.id] ?? true;
				const spaceSessions = bySpace.get(space.id) ?? [];
				return (
					<Collapsible
						key={space.id}
						asChild
						open={open}
						onOpenChange={(value) =>
							setOpenIds((current) => ({ ...current, [space.id]: value }))
						}
					>
						<SidebarMenuItem>
							<CollapsibleTrigger asChild>
								<SidebarMenuButton
									isActive={selectedSpaceId === space.id}
									onClick={() => onSelectSpace(space.id)}
								>
									<ChevronRight
										className={
											open
												? 'rotate-90 transition-transform'
												: 'transition-transform'
										}
									/>
									<span className="truncate">{space.name}</span>
								</SidebarMenuButton>
							</CollapsibleTrigger>
							<SidebarMenuBadge>{space.session_count}</SidebarMenuBadge>
							<DropdownMenu>
								<DropdownMenuTrigger asChild>
									<SidebarMenuAction>
										<Ellipsis />
									</SidebarMenuAction>
								</DropdownMenuTrigger>
								<DropdownMenuContent className="w-auto" side="right" align="start">
									<DropdownMenuItem onClick={() => onNewSession(space.id)}>
										<Plus />
										{t('chat.space.newSession')}
									</DropdownMenuItem>
									<DropdownMenuItem onClick={() => onRenameSpace(space)}>
										<Pencil />
										{t('session-menu.rename')}
									</DropdownMenuItem>
									<DropdownMenuItem
										variant="destructive"
										onClick={() => onDeleteSpace(space)}
									>
										<Trash2 />
										{t('session-menu.delete')}
									</DropdownMenuItem>
								</DropdownMenuContent>
							</DropdownMenu>
							<CollapsibleContent>
								<SidebarMenu className="pl-4">
									{spaceSessions.map((view) => (
										<SessionRow
											key={view.session.id}
											session={view.session}
											active={activeSessionId === view.session.id}
											showSourceIcon={showSourceIcons}
											badgeText={format(new Date(view.session.created_at), 'HH:mm')}
											onOpen={() => onOpenSession(view.session)}
											onRename={() => onRenameSession(view.session)}
											onDelete={() => onDeleteSession(view.session)}
										/>
									))}
								</SidebarMenu>
							</CollapsibleContent>
						</SidebarMenuItem>
					</Collapsible>
				);
			})}

			{legacy.length > 0 && (
				<Collapsible asChild defaultOpen>
					<SidebarMenuItem>
						<CollapsibleTrigger asChild>
							<SidebarMenuButton>
								<ChevronRight />
								<span className="truncate">{t('chat.space.legacy')}</span>
							</SidebarMenuButton>
						</CollapsibleTrigger>
						<SidebarMenuBadge>{legacy.length}</SidebarMenuBadge>
						<CollapsibleContent>
							<SidebarMenu className="pl-4">
								{legacy.map((view) => (
									<SessionRow
										key={view.session.id}
										session={view.session}
										active={activeSessionId === view.session.id}
										showSourceIcon={showSourceIcons}
										badgeText={format(new Date(view.session.created_at), 'MMM dd')}
										onOpen={() => onOpenSession(view.session)}
										onRename={() => onRenameSession(view.session)}
										onDelete={() => onDeleteSession(view.session)}
									/>
								))}
							</SidebarMenu>
						</CollapsibleContent>
					</SidebarMenuItem>
				</Collapsible>
			)}
		</>
	);
}
```

- [ ] **Step 3: Typecheck**

Run:

```bash
cd user-web
pnpm build
```

Expected: build succeeds (the component is not yet imported anywhere).

- [ ] **Step 4: Commit**

```bash
git add user-web/src/components/dialog/SpaceNameDialog.tsx \
        user-web/src/components/space/SpaceList.tsx
git commit -m "$(cat <<'EOF'
feat(spaces): add space list and name dialog components

Co-Authored-By: Claude Code <noreply@anthropic.com>
EOF
)"
```

---

### Task 8: Wire spaces into the chat page

**Files:**
- Modify: `user-web/src/pages/chat/index.tsx`
- Test: `cd user-web && pnpm build && pnpm lint`

**Interfaces:**
- Consumes: `useSpaces`、`SpaceList`、`SpaceNameDialog`、`createPlatformSession(agentId, spaceId?)`。
- Produces: 侧边栏两级列表、空间增删改、按空间新建会话、历史会话分组。

- [ ] **Step 1: Add state and hooks**

In `user-web/src/pages/chat/index.tsx`, add imports:

```ts
import { getUserId } from '@/api/client';
import type { Space } from '@/api/platform';
import { SpaceNameDialog } from '@/components/dialog/SpaceNameDialog';
import { SpaceList } from '@/components/space/SpaceList';
import { useSpaces } from '@/hooks/useSpaces';
```

Inside `ChatPageInner`, after `useSessions`:

```ts
	const {
		spaces,
		refetch: refetchSpaces,
		create: createSpace,
		rename: renameSpace,
		remove: removeSpace,
	} = useSpaces(urlAgentId ?? null);

	const [selectedSpaceId, setSelectedSpaceId] = useState<string | null>(null);
	const [renameSpaceTarget, setRenameSpaceTarget] = useState<Space | null>(null);
	const [deleteSpaceTarget, setDeleteSpaceTarget] = useState<Space | null>(null);
```

Add a persistence effect:

```ts
	const spaceKey = urlAgentId
		? `chat_space_${getUserId()}_${urlAgentId}`
		: null;

	useEffect(() => {
		if (!spaceKey) return;
		setSelectedSpaceId(localStorage.getItem(spaceKey));
	}, [spaceKey]);

	useEffect(() => {
		if (!urlSessionId) return;
		const workspaceId = sessions.find((v) => v.session.id === urlSessionId)
			?.session.config.workspace_id;
		if (workspaceId && spaces.some((space) => space.id === workspaceId)) {
			setSelectedSpaceId(workspaceId);
			if (spaceKey) localStorage.setItem(spaceKey, workspaceId);
		}
	}, [urlSessionId, sessions, spaces, spaceKey]);
```

- [ ] **Step 2: Add handlers**

Replace `handleCreateSession` with:

```ts
	const handleCreateSession = async (spaceId?: string) => {
		if (!urlAgentId) return;
		try {
			const res = await createPlatformSession(urlAgentId, spaceId);
			setSelectedSpaceId(res.space_id);
			if (spaceKey) localStorage.setItem(spaceKey, res.space_id);
			await Promise.all([refetchSessions(), refetchSpaces()]);
			navigate(`/chat/${urlAgentId}/${res.session_id}`);
		} catch (error) {
			console.error(error);
		}
	};

	const handleCreateSpace = async () => {
		if (!urlAgentId) return;
		const space = await createSpace();
		setSelectedSpaceId(space.id);
		if (spaceKey) localStorage.setItem(spaceKey, space.id);
		await refetchSpaces();
	};

	const handleRenameSpace = async (name: string) => {
		if (!renameSpaceTarget) return;
		await renameSpace(renameSpaceTarget.id, name);
		await refetchSpaces();
	};

	const handleDeleteSpace = async () => {
		if (!deleteSpaceTarget) return;
		try {
			await removeSpace(deleteSpaceTarget.id);
		} catch {
			// `client` already toasts the 409 detail; keep the dialog open.
			return;
		}
		if (selectedSpaceId === deleteSpaceTarget.id) {
			setSelectedSpaceId(null);
			if (spaceKey) localStorage.removeItem(spaceKey);
		}
		await refetchSpaces();
	};

	const handleSelectSpace = (spaceId: string) => {
		setSelectedSpaceId(spaceId);
		if (spaceKey) localStorage.setItem(spaceKey, spaceId);
	};
```

- [ ] **Step 3: Replace the session groups with `SpaceList`**

In the sidebar, remove the `todaySessions` / `earlierSessions` declarations
and both `SidebarGroup` blocks that render them. Render instead:

```tsx
<SidebarGroup>
	<SidebarGroupLabel className="justify-between">
		{t('chat.space.label')}
		<span className="text-[10px] text-text-data font-mono">{spaces.length}</span>
	</SidebarGroupLabel>
	<SidebarGroupContent className="flex min-h-0 flex-1 flex-col">
		<SidebarMenu className="mb-2 flex flex-col gap-2">
			<Button
				id="tour-create-session"
				onClick={() => handleCreateSession(selectedSpaceId ?? undefined)}
			>
				<Plus />
				{t('chat.newSession')}
			</Button>
			<Button variant="outline" onClick={handleCreateSpace}>
				<Plus />
				{t('chat.space.newSpace')}
			</Button>
		</SidebarMenu>
		<div className="no-scrollbar min-h-0 flex-1 overflow-y-auto">
			{spaces.length === 0 && sessions.length === 0 ? (
				<Empty className="border-none py-4 min-h-50">
					<EmptyHeader>
						<EmptyMedia variant="icon">
							<MessageSquareDashed />
						</EmptyMedia>
						<EmptyTitle>{t('chat.space.empty')}</EmptyTitle>
					</EmptyHeader>
				</Empty>
			) : (
				<SidebarMenu>
					<SpaceList
						spaces={spaces}
						sessions={sessions}
						activeSessionId={urlSessionId ?? null}
						selectedSpaceId={selectedSpaceId}
						showSourceIcons={showSourceIcons}
						onSelectSpace={handleSelectSpace}
						onOpenSession={(session) => {
							navigate(`/chat/${urlAgentId}/${session.id}`);
							setOpenMobile(false);
						}}
						onNewSession={(spaceId) => handleCreateSession(spaceId)}
						onRenameSpace={(space) => setRenameSpaceTarget(space)}
						onDeleteSpace={(space) => setDeleteSpaceTarget(space)}
						onRenameSession={(session) => {
							setRenameSession(session);
							setRenameOpen(true);
						}}
						onDeleteSession={(session) => requestDeleteSession(session)}
					/>
				</SidebarMenu>
			)}
		</div>
	</SidebarGroupContent>
</SidebarGroup>
```

The old separate "新建会话" `SidebarMenu` block is removed; both buttons now
live in the header above the scrolling list. After removing `todaySessions` /
`earlierSessions`, delete the now-unused `format` / `isToday` imports if
`pnpm lint` reports them.

- [ ] **Step 4: Render the space dialogs**

Before the closing root `<div>`, add:

```tsx
<SpaceNameDialog
	open={renameSpaceTarget !== null}
	onOpenChange={(open) => {
		if (!open) setRenameSpaceTarget(null);
	}}
	title={t('chat.space.renameTitle')}
	description={t('chat.space.renameDescription')}
	label={t('chat.space.nameLabel')}
	placeholder={t('chat.space.namePlaceholder')}
	currentName={renameSpaceTarget?.name ?? ''}
	onConfirm={handleRenameSpace}
/>

<DeleteDialog
	open={deleteSpaceTarget !== null}
	onOpenChange={(open) => {
		if (!open) setDeleteSpaceTarget(null);
	}}
	title={t('chat.space.deleteTitle')}
	description={t('chat.space.deleteDescription', {
		name: deleteSpaceTarget?.name ?? '',
	})}
	onConfirm={handleDeleteSpace}
/>
```

- [ ] **Step 5: Typecheck and lint**

Run:

```bash
cd user-web
pnpm build
pnpm lint
```

Expected: both succeed.

- [ ] **Step 6: Commit**

```bash
git add user-web/src/pages/chat/index.tsx
git commit -m "$(cat <<'EOF'
feat(spaces): render spaces in the chat sidebar

Co-Authored-By: Claude Code <noreply@anthropic.com>
EOF
)"
```

---

### Task 9: End-to-end verification

**Files:**
- No source changes; verification only.

- [ ] **Step 1: Run the backend suite**

Run:

```bash
cd backend
python -m pytest -q
```

Expected: all pass.

- [ ] **Step 2: Build the frontend**

Run:

```bash
cd user-web
pnpm build
pnpm lint
```

Expected: both succeed.

- [ ] **Step 3: Rebuild and restart the stack**

Run:

```bash
cd E:/my_project/my_agent
docker compose build backend user-web
docker compose up -d backend user-web
```

- [ ] **Step 4: Verify isolation from the shell**

Run:

```bash
docker exec agent-platform-backend-1 sh -c 'ls -la /app/data/workspaces'
```

Expected: directories are named by 32-hex space IDs, not agent IDs.

- [ ] **Step 5: Manual UI walkthrough**

1. Log in as user A, open an agent.
2. Create space “S1”, create session “A1” inside it.
3. Upload a file in A1.
4. Create session “A2” inside S1; confirm the model can see the uploaded file
   (ask it to list the workspace root).
5. Create space “S2”, create session “A3”; confirm the file from S1 is not
   visible.
6. Log in as user B, open the same agent; confirm no S1/S2 content is visible
   and the space list is empty.
7. Try deleting S1 while it has sessions → expect a 409 toast.
8. Delete both sessions, then try deleting S1 again; if the uploaded file is
   still present, expect a 409. Remove the file, then delete → success.
9. Create a session with no selected space → confirm a temporary space appears
   with the session, named “临时空间 …”.

- [ ] **Step 6: Commit any verification fixes**

Only if the walkthrough required code changes; otherwise nothing to commit.

---

## Plan Self-Review

- **Spec coverage:** 5.1 → Task 1；5.2 → Tasks 2/3/4；5.3 → Task 3；5.4 → Task 4；5.5 → Tasks 3/4；6.1 → Task 5；6.2 → Tasks 6/7/8；7 → Task 2；8 → Tasks 1–9；9 → 各任务的边界处理；10 → 任务顺序一致。
- **Placeholders:** 无 TBD/TODO；每个实现步骤都有完整代码或明确的修改点。
- **Type consistency:** `SpacedLocalWorkspaceManager`、`PlatformSpace`、`Space`、`space_dir`、`has_user_files`、`useSpaces`、`SpaceList` 的命名在前后任务中保持一致。
- **已知偏差：** 前端没有测试框架，Task 5–8 以 `pnpm build`/`pnpm lint` 和手工端到端为准；这是仓库现状，不是遗漏。
