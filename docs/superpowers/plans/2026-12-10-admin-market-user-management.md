# 管理端用户 / MCP 市场 / 技能市场增强 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为管理端补齐用户编辑/硬删除、MCP 市场详情与工具调用测试、技能市场详情与重新上传，并提供手动同步到已绑定智能体的能力。

**Architecture:** 后端在现有 FastAPI 路由上新增详情/编辑/测试/同步接口，MCP 采用请求级临时连接（用后即关），技能压缩包解压复用现有安全解压逻辑；前端用 Drawer 承载详情，用 JSON Schema 自动表单承载工具参数。市场仍是模板库，编辑默认不传播，只有显式"同步"才更新 preset。

**Tech Stack:** Python 3.12 / FastAPI / SQLAlchemy async / Pydantic / AgentScope MCP；React 19 / TypeScript / antd 5 / Vite；pytest + httpx。

## Global Constraints

- 所有新增管理接口必须经过 `require_admin`。
- 不新增数据库表或列；`AgentPreset` / `PresetSkill` 只增加带默认值的字段。
- 市场编辑默认不影响已绑定智能体；同步只改 preset，下次会话访问生效。
- 技能预览解压上限 100MB、文件数上限 2000；单文件预览上限 256KB；不提供下载。
- MCP 连接超时 30 秒；工具调用超时取 `execution_timeout`，否则 60 秒；结果超过 256KB 截断。
- 敏感配置（`env`、`headers`）默认脱敏，可展开查看。
- 遵循 `design-system/agent-platform/MASTER.md`：操作列最多 2 个直接按钮，危险操作红色二次确认。
- 后端测试命令：`cd backend && uv run pytest ...`；前端构建命令：`cd admin-web && npm run build`。

---

### Task 1: Preset 记录市场引用

**Files:**
- Modify: `backend/src/agent_platform/agents/presets.py`
- Modify: `backend/src/agent_platform/api/admin_agents.py`
- Test: `backend/tests/test_admin_market.py`

**Interfaces:**
- Consumes: 现有 `AgentPreset`、`PresetSkill`、`load_preset()`、`add_agent_mcp_from_market`、`add_agent_skill_from_market`。
- Produces: `AgentPreset.mcp_market_refs: dict[str, str]`（MCP 本地名 → market id）；`PresetSkill.market_id: str`。

- [ ] **Step 1: 写失败测试**

在 `backend/tests/test_admin_market.py` 末尾追加：

```python
async def test_market_binding_records_market_references(client, app):
    token = await login(client)
    admin_id = await _admin_id(app)
    agent_id = await _seed_agent(app, admin_id, "Writer")

    mcp = await client.post(
        "/api/admin/market/mcps",
        headers=auth(token),
        json=_mcp_payload(),
    )
    mcp_id = mcp.json()["mcp"]["id"]
    await client.post(
        f"/api/admin/agents/{agent_id}/mcps/from-market?owner_id={admin_id}",
        headers=auth(token),
        json={"market_id": mcp_id},
    )

    skill = await client.post(
        "/api/admin/market/skills/upload",
        headers=auth(token),
        data={"name": "demo", "description": ""},
        files={"file": ("demo.zip", _skill_zip(), "application/zip")},
    )
    skill_id = skill.json()["skill"]["id"]
    await client.post(
        f"/api/admin/agents/{agent_id}/skills/from-market?owner_id={admin_id}",
        headers=auth(token),
        json={"market_id": skill_id},
    )

    preset = (
        await client.get(
            f"/api/admin/agents/{agent_id}/preset?owner_id={admin_id}",
            headers=auth(token),
        )
    ).json()["preset"]
    assert preset["mcp_market_refs"] == {"filesystem": mcp_id}
    assert preset["skills"][0]["market_id"] == skill_id
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd backend && uv run pytest tests/test_admin_market.py::test_market_binding_records_market_references -v`

Expected: FAIL，`KeyError: 'mcp_market_refs'` 或断言失败。

- [ ] **Step 3: 实现**

`backend/src/agent_platform/agents/presets.py`：

```python
class PresetSkill(BaseModel):
    """A skill the platform installs into an agent's workspace."""

    name: str
    source: Literal["hub", "upload", "market"] = "hub"
    hub_id: str = ""
    card_id: str = ""
    version: str | None = None
    # Market entry this skill was copied from; empty for direct uploads.
    market_id: str = ""
    # Path relative to Settings.data_dir, for uploaded archives.
    archive_path: str = ""
    fmt: Literal["zip", "tar", "tar.gz"] = "zip"


class AgentPreset(BaseModel):
    ...
    mcps: list[MCPClient] = Field(default_factory=list)
    # Local MCP name -> market entry id. Used by the manual sync action.
    mcp_market_refs: dict[str, str] = Field(default_factory=dict)
    skills: list[PresetSkill] = Field(default_factory=list)
```

`backend/src/agent_platform/api/admin_agents.py`：

```python
    preset.mcps.append(client)
    preset.mcp_market_refs[name] = market.id
    row.config = preset.model_dump(mode="json")
```

`remove_agent_mcp` 中：

```python
    preset.mcps = remaining
    preset.mcp_market_refs.pop(mcp_name, None)
    row.config = preset.model_dump(mode="json")
```

`add_agent_skill_from_market` 的 `PresetSkill(...)` 增加：

```python
        market_id=market.id,
```

- [ ] **Step 4: 运行测试确认通过**

Run: `cd backend && uv run pytest tests/test_admin_market.py::test_market_binding_records_market_references -v`

Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add backend/src/agent_platform/agents/presets.py backend/src/agent_platform/api/admin_agents.py backend/tests/test_admin_market.py
git commit -m "feat(admin): record market references on preset bindings"
```

---

### Task 2: 用户编辑护栏与硬删除

**Files:**
- Modify: `backend/src/agent_platform/api/admin_users.py`
- Test: `backend/tests/test_admin_users.py`

**Interfaces:**
- Consumes: `User`、`AgentAssignment`、`PlatformSpace`、`SandboxAssignment`、`TraceSession`、`TraceMessage`、`storage.list_agents/list_knowledge_bases/list_sessions/list_credentials/list_voice_profiles`。
- Produces: `DELETE /api/admin/users/{user_id}` 变为硬删除；`PATCH` 增加降级/禁用护栏。

- [ ] **Step 1: 写失败测试**

在 `backend/tests/test_admin_users.py` 末尾追加：

```python
async def test_admin_cannot_demote_self(client):
    token = await login(client)
    me = await client.get("/api/auth/me", headers=auth(token))
    response = await client.patch(
        f"/api/admin/users/{me.json()['id']}",
        headers=auth(token),
        json={"role": "user"},
    )
    assert response.status_code == 400
    assert "降级" in response.json()["detail"]


async def test_delete_user_cleans_assignments_and_sessions(client, app):
    from agent_platform.db.models import AgentAssignment, User
    from tests.test_admin_agents import _seed_credential

    token = await login(client)
    admin_id = await _admin_id(app)
    agent_id = await _seed_agent(app, admin_id, "Writer")
    credential_id = await _seed_credential(app, admin_id)
    await client.put(
        f"/api/admin/agents/{agent_id}/preset?owner_id={admin_id}",
        headers=auth(token),
        json={
            "chat_model_config": {
                "type": "openai_credential",
                "credential_id": credential_id,
                "model": "gpt-4o-mini",
                "model_class": "",
                "parameters": {},
            }
        },
    )

    created = await client.post(
        "/api/admin/users",
        headers=auth(token),
        json={"username": "erase", "password": "erase123"},
    )
    user_id = created.json()["id"]
    await client.put(
        f"/api/admin/users/{user_id}/agents",
        headers=auth(token),
        json={"agents": [{"owner_id": admin_id, "agent_id": agent_id}]},
    )

    user_token = await login(client, "erase", "erase123")
    session = await client.post(
        f"/api/agents/{agent_id}/sessions", headers=auth(user_token)
    )
    assert session.status_code == 201, session.text
    assert await app.state.storage.list_sessions(user_id, agent_id) != []

    removed = await client.delete(
        f"/api/admin/users/{user_id}", headers=auth(token)
    )
    assert removed.status_code == 204, removed.text

    async with app.state.platform_session_factory() as session:
        assert await session.get(User, user_id) is None
        assert (
            await session.scalar(
                select(AgentAssignment).where(
                    AgentAssignment.user_id == user_id
                )
            )
        ) is None
    assert await app.state.storage.list_sessions(user_id, agent_id) == []


async def test_delete_user_guards(client, app):
    token = await login(client)
    me = await client.get("/api/auth/me", headers=auth(token))
    assert (
        await client.delete(
            f"/api/admin/users/{me.json()['id']}", headers=auth(token)
        )
    ).status_code == 400

    created = await client.post(
        "/api/admin/users",
        headers=auth(token),
        json={
            "username": "owner",
            "password": "owner123",
            "role": "admin",
        },
    )
    owner_id = created.json()["id"]
    await _seed_agent(app, owner_id, "Owned")
    response = await client.delete(
        f"/api/admin/users/{owner_id}", headers=auth(token)
    )
    assert response.status_code == 409
    assert "智能体" in response.json()["detail"]
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd backend && uv run pytest tests/test_admin_users.py::test_admin_cannot_demote_self tests/test_admin_users.py::test_delete_user_cleans_assignments_and_sessions tests/test_admin_users.py::test_delete_user_guards -v`

Expected: FAIL（降级成功、删除仍是禁用、无 409）。

- [ ] **Step 3: 实现**

`api/admin_users.py` 导入改为：

```python
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import (
    AgentAssignment,
    PlatformSpace,
    SandboxAssignment,
    TraceMessage,
    TraceSession,
    User,
)
```

新增辅助函数：

```python
async def _other_active_admins(session: AsyncSession, user_id: str) -> int:
    return (
        await session.scalar(
            select(func.count())
            .select_from(User)
            .where(
                User.role == "admin",
                User.status == "active",
                User.id != user_id,
            )
        )
    ) or 0
```

`update_user` 在修改前增加：

```python
    if user.role == "admin" and body.role == "user":
        if user.id == current["id"]:
            raise HTTPException(status_code=400, detail="不能降级自己")
        if await _other_active_admins(session, user.id) == 0:
            raise HTTPException(
                status_code=400, detail="不能降级最后一个管理员"
            )
    if (
        user.role == "admin"
        and body.status == "disabled"
        and await _other_active_admins(session, user.id) == 0
    ):
        raise HTTPException(
            status_code=400, detail="不能禁用最后一个管理员"
        )
```

把原 `disable_user` 整体替换为：

```python
@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
    user_id: str,
    request: Request,
    current: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    if user_id == current["id"]:
        raise HTTPException(status_code=400, detail="不能删除自己")
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    if user.role == "admin" and await _other_active_admins(
        session, user.id
    ) == 0:
        raise HTTPException(
            status_code=400, detail="不能删除最后一个管理员"
        )

    storage = request.app.state.storage
    if await storage.list_agents(user_id):
        raise HTTPException(
            status_code=409,
            detail="该用户名下仍有智能体，请先删除或转移",
        )
    if await storage.list_knowledge_bases(user_id):
        raise HTTPException(
            status_code=409,
            detail="该用户名下仍有知识库，请先删除",
        )

    assignments = (
        await session.execute(
            select(AgentAssignment).where(
                AgentAssignment.user_id == user_id
            )
        )
    ).scalars().all()
    for agent_id in {item.agent_id for item in assignments}:
        for record in await storage.list_sessions(user_id, agent_id):
            await storage.delete_session(user_id, agent_id, record.id)

    for credential in await storage.list_credentials(user_id):
        await storage.delete_credential(user_id, credential.id)
    for profile in await storage.list_voice_profiles(user_id):
        await storage.delete_voice_profile(user_id, profile.id)

    trace_ids = (
        await session.execute(
            select(TraceSession.session_id).where(
                TraceSession.user_id == user_id
            )
        )
    ).scalars().all()
    if trace_ids:
        await session.execute(
            delete(TraceMessage).where(
                TraceMessage.session_id.in_(trace_ids)
            )
        )
    await session.execute(
        delete(TraceSession).where(TraceSession.user_id == user_id)
    )
    await session.execute(
        delete(PlatformSpace).where(PlatformSpace.user_id == user_id)
    )
    await session.execute(
        delete(SandboxAssignment).where(
            SandboxAssignment.user_id == user_id
        )
    )
    await session.execute(
        delete(AgentAssignment).where(
            AgentAssignment.user_id == user_id
        )
    )
    await session.delete(user)

    await record_audit(
        session,
        user_id=current["id"],
        username=current["username"],
        action="user.delete",
        resource_type="user",
        resource_id=user_id,
        detail={"username": user.username, "role": user.role},
    )
    await session.commit()
```

> 若 `SessionRecord` 的构造参数与测试环境不符，改为走 `POST /api/agents/{agent_id}/sessions` 创建会话；测试断言不变。

- [ ] **Step 4: 运行测试确认通过**

Run: `cd backend && uv run pytest tests/test_admin_users.py -v`

Expected: 全部 PASS。

- [ ] **Step 5: 提交**

```bash
git add backend/src/agent_platform/api/admin_users.py backend/tests/test_admin_users.py
git commit -m "feat(admin): add user edit guards and hard delete"
```

---

### Task 3: 抽出可复用的技能解压逻辑

**Files:**
- Modify: `backend/src/agent_platform/workspace/preparation.py`
- Test: `backend/tests/test_workspace_preparation.py`（回归）

**Interfaces:**
- Produces: `safe_member_path(root, name)`、`extract_archive(archive, fmt, staging, *, max_bytes=..., max_files=None)`。
- 供 Task 5 的文件浏览复用。

- [ ] **Step 1: 重命名并加参数**

把 `_safe_member_path` 改名为 `safe_member_path`，`_extract_archive` 改名为 `extract_archive`，并更新本文件内所有调用。

`extract_archive` 签名与计数：

```python
def extract_archive(
    archive: str,
    fmt: str,
    staging: str,
    *,
    max_bytes: int = _MAX_EXTRACTED_BYTES,
    max_files: int | None = None,
) -> None:
    """Extract a skill archive under ``staging`` with size/file ceilings."""
    total = 0
    count = 0
    if fmt == "zip":
        with zipfile.ZipFile(archive) as zf:
            for info in zf.infolist():
                total += info.file_size
                count += 0 if info.is_dir() else 1
                if total > max_bytes:
                    raise ValueError("skill archive exceeds size limit")
                if max_files is not None and count > max_files:
                    raise ValueError("skill archive has too many files")
                target = safe_member_path(staging, info.filename)
                if info.is_dir():
                    os.makedirs(target, exist_ok=True)
                    continue
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with zf.open(info) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
        return

    mode = "r:gz" if fmt == "tar.gz" else "r"
    with tarfile.open(archive, mode) as tf:
        for member in tf:
            total += member.size
            count += 1 if member.isfile() else 0
            if total > max_bytes:
                raise ValueError("skill archive exceeds size limit")
            if max_files is not None and count > max_files:
                raise ValueError("skill archive has too many files")
            target = safe_member_path(staging, member.name)
            if member.isdir():
                os.makedirs(target, exist_ok=True)
            elif member.isfile():
                os.makedirs(os.path.dirname(target), exist_ok=True)
                src = tf.extractfile(member)
                if src is None:
                    raise ValueError(f"unreadable archive member: {member.name}")
                with src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
```

- [ ] **Step 2: 跑回归测试**

Run: `cd backend && uv run pytest tests/test_workspace_preparation.py -v`

Expected: 全部 PASS。

- [ ] **Step 3: 提交**

```bash
git add backend/src/agent_platform/workspace/preparation.py
git commit -m "refactor: expose safe skill archive extraction"
```

---

### Task 4: MCP 市场详情、编辑、工具列表、调用测试与同步

**Files:**
- Modify: `backend/src/agent_platform/api/admin_market.py`
- Test: `backend/tests/test_admin_market.py`

**Interfaces:**
- Consumes: `_mcp_session`（测试可 monkeypatch）、`load_preset`、`AgentSettings`、`MCPClient`。
- Produces:
  - `GET /api/admin/market/mcps/{id}` → `{mcp, bound_agents}`
  - `PUT /api/admin/market/mcps/{id}` → `{mcp, bound_agents}`
  - `GET /api/admin/market/mcps/{id}/tools` → `{tools, error, cached}`
  - `POST /api/admin/market/mcps/{id}/tools/{name}/call` → `{ok, elapsed_ms, content, error, truncated}`
  - `POST /api/admin/market/mcps/{id}/sync` → `{updated_agents, updated_mcps}`

- [ ] **Step 1: 写失败测试**

在 `backend/tests/test_admin_market.py` 追加：

```python
from contextlib import asynccontextmanager

from agentscope.message import TextBlock, ToolResultState

from agent_platform.api import admin_market


class _FakeTool:
    name = "echo"
    description = "回显"
    input_schema = {
        "type": "object",
        "properties": {"text": {"type": "string"}},
        "required": ["text"],
    }
    annotations = None

    async def __call__(self, **kwargs):
        class Chunk:
            state = ToolResultState.SUCCESS
            content = [TextBlock(text=kwargs.get("text", ""))]

        return Chunk()


class _FakeMCPClient:
    execution_timeout = 5

    async def list_raw_tools(self):
        return [_FakeTool()]

    async def get_tool(self, name):
        assert name == "echo"
        return _FakeTool()


@asynccontextmanager
async def _fake_session(config):
    yield _FakeMCPClient()


async def test_mcp_detail_edit_tools_and_call(client, app, monkeypatch):
    monkeypatch.setattr(admin_market, "_mcp_session", _fake_session)
    token = await login(client)
    created = await client.post(
        "/api/admin/market/mcps",
        headers=auth(token),
        json=_mcp_payload(),
    )
    market_id = created.json()["mcp"]["id"]

    detail = await client.get(
        f"/api/admin/market/mcps/{market_id}", headers=auth(token)
    )
    assert detail.status_code == 200
    assert detail.json()["mcp"]["name"] == "filesystem"

    tools = await client.get(
        f"/api/admin/market/mcps/{market_id}/tools", headers=auth(token)
    )
    assert tools.json()["error"] is None
    assert tools.json()["tools"][0]["name"] == "echo"

    called = await client.post(
        f"/api/admin/market/mcps/{market_id}/tools/echo/call",
        headers=auth(token),
        json={"arguments": {"text": "hello"}},
    )
    assert called.json()["ok"] is True
    assert called.json()["content"][0]["text"] == "hello"

    edited = await client.put(
        f"/api/admin/market/mcps/{market_id}",
        headers=auth(token),
        json={"name": "filesystem2", "description": "新描述"},
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["mcp"]["name"] == "filesystem2"
    assert edited.json()["mcp"]["config"]["name"] == "filesystem2"


async def test_mcp_sync_updates_bound_agents(client, app):
    token = await login(client)
    admin_id = await _admin_id(app)
    agent_id = await _seed_agent(app, admin_id, "Writer")
    created = await client.post(
        "/api/admin/market/mcps",
        headers=auth(token),
        json=_mcp_payload(),
    )
    market_id = created.json()["mcp"]["id"]
    await client.post(
        f"/api/admin/agents/{agent_id}/mcps/from-market?owner_id={admin_id}",
        headers=auth(token),
        json={"market_id": market_id},
    )
    await client.put(
        f"/api/admin/market/mcps/{market_id}",
        headers=auth(token),
        json={"description": "updated"},
    )

    synced = await client.post(
        f"/api/admin/market/mcps/{market_id}/sync", headers=auth(token)
    )
    assert synced.status_code == 200
    assert synced.json()["updated_agents"] == 1
    assert synced.json()["updated_mcps"] == 1
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd backend && uv run pytest tests/test_admin_market.py::test_mcp_detail_edit_tools_and_call tests/test_admin_market.py::test_mcp_sync_updates_bound_agents -v`

Expected: FAIL，404 或路由不存在。

- [ ] **Step 3: 实现**

`api/admin_market.py` 顶部导入补充：

```python
import asyncio
import json
import shutil
import time
from contextlib import asynccontextmanager

from agentscope.message import ToolResultState
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import AgentSettings, MarketMCP, MarketSkill
from ..agents.presets import (
    AgentPreset,
    archive_format,
    load_preset,
    validate_skill_archive,
)
from ..security.audit import record_audit
from ..workspace.preparation import extract_archive
```

新增请求模型：

```python
class MarketMCPUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    config: MCPClient | None = None


class MarketSkillUpdate(BaseModel):
    name: str | None = None
    description: str | None = None


class ToolCallIn(BaseModel):
    arguments: dict = {}
```

新增辅助函数：

```python
_TOOL_CACHE: dict[tuple[str, str], tuple[float, list[dict]]] = {}
_TOOL_CACHE_TTL = 60.0


def _mcp_matches(preset: AgentPreset, market: MarketMCP) -> list:
    result = []
    for mcp in preset.mcps:
        ref = preset.mcp_market_refs.get(mcp.name, "")
        if ref == market.id or (not ref and mcp.name == market.name):
            result.append(mcp)
    return result


def _skill_matches(preset: AgentPreset, market: MarketSkill) -> list:
    result = []
    for skill in preset.skills:
        if skill.market_id == market.id or (
            not skill.market_id and skill.name == market.name
        ):
            result.append(skill)
    return result


async def _bound_agents(session: AsyncSession, kind: str, market) -> int:
    rows = (await session.execute(select(AgentSettings))).scalars().all()
    count = 0
    for row in rows:
        preset = load_preset(row)
        matched = (
            _mcp_matches(preset, market)
            if kind == "mcp"
            else _skill_matches(preset, market)
        )
        if matched:
            count += 1
    return count


@asynccontextmanager
async def _mcp_session(config: dict):
    """Open a request-scoped MCP connection. Tests monkeypatch this."""
    client = MCPClient.model_validate(config)
    try:
        await asyncio.wait_for(client.connect(), timeout=30)
        yield client
    finally:
        try:
            await client.close(ignore_errors=True)
        except Exception:
            pass


def _serialize_block(block) -> dict:
    if hasattr(block, "model_dump"):
        try:
            return block.model_dump(mode="json")
        except Exception:
            pass
    return {"type": "text", "text": str(block)}


def _tool_out(tool) -> dict:
    annotations = getattr(tool, "annotations", None)
    return {
        "name": tool.name,
        "description": tool.description or "",
        "input_schema": tool.input_schema or {},
        "read_only": bool(
            getattr(annotations, "read_only_hint", False)
        ),
        "enabled": True,
    }


def _content_text(content: list[dict]) -> str:
    return "\n".join(
        str(block.get("text", ""))
        for block in content
        if block.get("type") == "text"
    ).strip()
```

在 MCP 市场区块末尾追加端点：

```python
@router.get("/mcps/{market_id}")
async def get_market_mcp(
    market_id: str,
    session: AsyncSession = Depends(get_session),
) -> dict:
    row = await session.get(MarketMCP, market_id)
    if row is None:
        raise HTTPException(status_code=404, detail="MCP 不存在")
    return {
        "mcp": _mcp_out(row),
        "bound_agents": await _bound_agents(session, "mcp", row),
    }


@router.put("/mcps/{market_id}")
async def update_market_mcp(
    market_id: str,
    body: MarketMCPUpdate,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    row = await session.get(MarketMCP, market_id)
    if row is None:
        raise HTTPException(status_code=404, detail="MCP 不存在")
    name = (body.name if body.name is not None else row.name).strip()
    if not name:
        raise HTTPException(status_code=400, detail="MCP 名称不能为空")
    taken = await session.scalar(
        select(MarketMCP.id).where(
            MarketMCP.name == name, MarketMCP.id != row.id
        )
    )
    if taken is not None:
        raise HTTPException(status_code=409, detail=f"MCP 名称已存在：{name}")
    config = body.config or MCPClient.model_validate(row.config)
    config = config.model_copy(update={"name": name})
    row.name = name
    if body.description is not None:
        row.description = body.description
    row.config = config.model_dump(mode="json")
    await record_audit(
        session,
        user_id=user["id"],
        username=user["username"],
        action="market.mcp.update",
        resource_type="market_mcp",
        resource_id=row.id,
        detail={"name": name},
    )
    await session.commit()
    return {
        "mcp": _mcp_out(row),
        "bound_agents": await _bound_agents(session, "mcp", row),
    }


@router.get("/mcps/{market_id}/tools")
async def list_market_mcp_tools(
    market_id: str,
    refresh: bool = False,
    session: AsyncSession = Depends(get_session),
) -> dict:
    row = await session.get(MarketMCP, market_id)
    if row is None:
        raise HTTPException(status_code=404, detail="MCP 不存在")
    key = (
        row.id,
        row.updated_at.isoformat() if row.updated_at else "",
    )
    now = time.monotonic()
    cached = _TOOL_CACHE.get(key)
    if cached and not refresh and now - cached[0] < _TOOL_CACHE_TTL:
        return {"tools": cached[1], "error": None, "cached": True}
    try:
        async with _mcp_session(row.config) as client:
            raw = await asyncio.wait_for(
                client.list_raw_tools(), timeout=30
            )
        tools = [_tool_out(tool) for tool in raw]
        _TOOL_CACHE[key] = (now, tools)
        return {"tools": tools, "error": None, "cached": False}
    except Exception as exc:
        return {
            "tools": [],
            "error": f"{type(exc).__name__}: {exc}",
            "cached": False,
        }


@router.post("/mcps/{market_id}/tools/{tool_name}/call")
async def call_market_mcp_tool(
    market_id: str,
    tool_name: str,
    body: ToolCallIn,
    session: AsyncSession = Depends(get_session),
) -> dict:
    row = await session.get(MarketMCP, market_id)
    if row is None:
        raise HTTPException(status_code=404, detail="MCP 不存在")
    if not isinstance(body.arguments, dict):
        raise HTTPException(status_code=400, detail="参数必须是 JSON 对象")
    started = time.monotonic()
    try:
        async with _mcp_session(row.config) as client:
            tool = await client.get_tool(tool_name)
            chunk = await asyncio.wait_for(
                tool(**body.arguments),
                timeout=client.execution_timeout or 60,
            )
        content = [_serialize_block(block) for block in chunk.content]
        ok = chunk.state != ToolResultState.ERROR
        payload = {
            "ok": ok,
            "elapsed_ms": int((time.monotonic() - started) * 1000),
            "content": content,
            "error": None if ok else (_content_text(content) or "工具返回错误"),
            "truncated": False,
        }
        encoded = json.dumps(payload, ensure_ascii=False)
        if len(encoded.encode("utf-8")) > 256 * 1024:
            payload["content"] = [
                {"type": "text", "text": encoded[: 256 * 1024]}
            ]
            payload["truncated"] = True
        return payload
    except Exception as exc:
        return {
            "ok": False,
            "elapsed_ms": int((time.monotonic() - started) * 1000),
            "content": [],
            "error": f"{type(exc).__name__}: {exc}",
            "truncated": False,
        }


@router.post("/mcps/{market_id}/sync")
async def sync_market_mcp(
    market_id: str,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    row = await session.get(MarketMCP, market_id)
    if row is None:
        raise HTTPException(status_code=404, detail="MCP 不存在")
    rows = (await session.execute(select(AgentSettings))).scalars().all()
    agents = 0
    updated = 0
    for settings_row in rows:
        preset = load_preset(settings_row)
        matched = _mcp_matches(preset, row)
        if not matched:
            continue
        names = {mcp.name for mcp in matched}
        preset.mcps = [
            MCPClient.model_validate({**row.config, "name": mcp.name})
            if mcp.name in names
            else mcp
            for mcp in preset.mcps
        ]
        for name in names:
            preset.mcp_market_refs[name] = row.id
        settings_row.config = preset.model_dump(mode="json")
        agents += 1
        updated += len(names)
    await record_audit(
        session,
        user_id=user["id"],
        username=user["username"],
        action="market.mcp.sync",
        resource_type="market_mcp",
        resource_id=row.id,
        detail={"updated_agents": agents, "updated_mcps": updated},
    )
    await session.commit()
    return {"updated_agents": agents, "updated_mcps": updated}
```

- [ ] **Step 4: 运行测试确认通过**

Run: `cd backend && uv run pytest tests/test_admin_market.py -v`

Expected: 全部 PASS。

- [ ] **Step 5: 提交**

```bash
git add backend/src/agent_platform/api/admin_market.py backend/tests/test_admin_market.py
git commit -m "feat(admin): add MCP market detail, tool testing and sync"
```

---

### Task 5: 技能市场详情、文件浏览、重新上传与同步

**Files:**
- Modify: `backend/src/agent_platform/api/admin_market.py`
- Test: `backend/tests/test_admin_market.py`

**Interfaces:**
- Consumes: Task 3 的 `extract_archive`；`_write_archive`、`_relative_archive`。
- Produces:
  - `GET /api/admin/market/skills/{id}` → `{skill, bound_agents}`
  - `PUT /api/admin/market/skills/{id}` → `{skill, bound_agents}`
  - `GET /api/admin/market/skills/{id}/files` → `{files, total_bytes, error}`
  - `GET /api/admin/market/skills/{id}/file?path=` → `{path, size, truncated, binary, content}`
  - `POST /api/admin/market/skills/{id}/reupload` → `{skill}`
  - `POST /api/admin/market/skills/{id}/sync` → `{updated_agents, updated_skills}`

- [ ] **Step 1: 写失败测试**

在 `backend/tests/test_admin_market.py` 追加：

```python
def _skill_zip_v2() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("demo/SKILL.md", "# Demo Skill v2\n")
        archive.writestr("demo/scripts/run.py", "print('v2')\n")
        archive.writestr("demo/logo.bin", b"\x00\x01\x02")
    return buffer.getvalue()


async def test_skill_detail_files_preview_and_reupload(client, app):
    token = await login(client)
    uploaded = await client.post(
        "/api/admin/market/skills/upload",
        headers=auth(token),
        data={"name": "demo", "description": ""},
        files={"file": ("demo.zip", _skill_zip_v2(), "application/zip")},
    )
    skill_id = uploaded.json()["skill"]["id"]

    detail = await client.get(
        f"/api/admin/market/skills/{skill_id}", headers=auth(token)
    )
    assert detail.status_code == 200
    assert detail.json()["skill"]["archive_size"] > 0

    files = await client.get(
        f"/api/admin/market/skills/{skill_id}/files", headers=auth(token)
    )
    paths = [item["path"] for item in files.json()["files"]]
    assert "demo/SKILL.md" in paths
    assert "demo/scripts/run.py" in paths

    text = await client.get(
        f"/api/admin/market/skills/{skill_id}/file",
        headers=auth(token),
        params={"path": "demo/SKILL.md"},
    )
    assert text.json()["content"] == "# Demo Skill v2\n"
    assert text.json()["binary"] is False

    binary = await client.get(
        f"/api/admin/market/skills/{skill_id}/file",
        headers=auth(token),
        params={"path": "demo/logo.bin"},
    )
    assert binary.json()["binary"] is True

    traversal = await client.get(
        f"/api/admin/market/skills/{skill_id}/file",
        headers=auth(token),
        params={"path": "../secret.txt"},
    )
    assert traversal.status_code == 400

    reuploaded = await client.post(
        f"/api/admin/market/skills/{skill_id}/reupload",
        headers=auth(token),
        files={"file": ("demo2.zip", _skill_zip(), "application/zip")},
    )
    assert reuploaded.status_code == 200, reuploaded.text
    text = await client.get(
        f"/api/admin/market/skills/{skill_id}/file",
        headers=auth(token),
        params={"path": "demo/SKILL.md"},
    )
    assert text.json()["content"] == "# Demo Skill\n"


async def test_skill_reupload_rejects_hub_source(client, app):
    token = await login(client)
    uploaded = await client.post(
        "/api/admin/market/skills/upload",
        headers=auth(token),
        data={"name": "demo", "description": ""},
        files={"file": ("demo.zip", _skill_zip(), "application/zip")},
    )
    skill_id = uploaded.json()["skill"]["id"]
    async with app.state.platform_session_factory() as session:
        from agent_platform.db.models import MarketSkill

        row = await session.get(MarketSkill, skill_id)
        row.source = "hub"
        await session.commit()

    response = await client.post(
        f"/api/admin/market/skills/{skill_id}/reupload",
        headers=auth(token),
        files={"file": ("demo.zip", _skill_zip(), "application/zip")},
    )
    assert response.status_code == 400


async def test_skill_sync_copies_new_archive(client, app):
    token = await login(client)
    admin_id = await _admin_id(app)
    agent_id = await _seed_agent(app, admin_id, "Writer")
    uploaded = await client.post(
        "/api/admin/market/skills/upload",
        headers=auth(token),
        data={"name": "demo", "description": ""},
        files={"file": ("demo.zip", _skill_zip(), "application/zip")},
    )
    skill_id = uploaded.json()["skill"]["id"]
    await client.post(
        f"/api/admin/agents/{agent_id}/skills/from-market?owner_id={admin_id}",
        headers=auth(token),
        json={"market_id": skill_id},
    )
    await client.post(
        f"/api/admin/market/skills/{skill_id}/reupload",
        headers=auth(token),
        files={"file": ("demo2.zip", _skill_zip_v2(), "application/zip")},
    )

    synced = await client.post(
        f"/api/admin/market/skills/{skill_id}/sync", headers=auth(token)
    )
    assert synced.status_code == 200
    assert synced.json()["updated_agents"] == 1
    assert synced.json()["updated_skills"] == 1

    preset = (
        await client.get(
            f"/api/admin/agents/{agent_id}/preset?owner_id={admin_id}",
            headers=auth(token),
        )
    ).json()["preset"]
    archive = (
        app.state.settings.data_dir + "/" + preset["skills"][0]["archive_path"]
    )
    with zipfile.ZipFile(archive) as zf:
        assert "# Demo Skill v2" in zf.read("demo/SKILL.md").decode()
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd backend && uv run pytest tests/test_admin_market.py::test_skill_detail_files_preview_and_reupload tests/test_admin_market.py::test_skill_reupload_rejects_hub_source tests/test_admin_market.py::test_skill_sync_copies_new_archive -v`

Expected: FAIL，404。

- [ ] **Step 3: 实现**

在 `api/admin_market.py` 增加导入：

```python
import os
```

新增辅助函数：

```python
def _skill_detail(request: Request, row: MarketSkill) -> dict:
    path = Path(request.app.state.settings.data_dir) / row.archive_path
    return {
        **_skill_out(row),
        "archive_size": path.stat().st_size if path.is_file() else 0,
    }


def _preview_root(request: Request, row: MarketSkill) -> Path:
    settings = request.app.state.settings
    archive = Path(settings.data_dir) / row.archive_path
    if not archive.is_file():
        raise HTTPException(
            status_code=400,
            detail="市场技能文件已丢失，请重新上传或安装",
        )
    root = Path(settings.data_dir) / "market-skill-preview" / row.id
    marker = root / ".stamp"
    stamp = str(archive.stat().st_mtime_ns)
    if not marker.is_file() or marker.read_text(encoding="utf-8") != stamp:
        shutil.rmtree(root, ignore_errors=True)
        root.mkdir(parents=True, exist_ok=True)
        extract_archive(
            str(archive),
            row.fmt,
            str(root),
            max_bytes=100 * 1024 * 1024,
            max_files=2000,
        )
        marker.write_text(stamp, encoding="utf-8")
    return root


def _preset_skill_store(request: Request) -> Path:
    directory = Path(request.app.state.settings.data_dir) / "preset-skills"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _write_preset_archive(request: Request, fmt: str) -> Path:
    suffix = {"zip": ".zip", "tar": ".tar", "tar.gz": ".tar.gz"}[fmt]
    return _preset_skill_store(request) / f"{uuid.uuid4().hex}{suffix}"
```

在技能市场区块末尾追加端点：

```python
@router.get("/skills/{market_id}")
async def get_market_skill(
    market_id: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    row = await session.get(MarketSkill, market_id)
    if row is None:
        raise HTTPException(status_code=404, detail="技能不存在")
    return {
        "skill": _skill_detail(request, row),
        "bound_agents": await _bound_agents(session, "skill", row),
    }


@router.put("/skills/{market_id}")
async def update_market_skill(
    market_id: str,
    body: MarketSkillUpdate,
    request: Request,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    row = await session.get(MarketSkill, market_id)
    if row is None:
        raise HTTPException(status_code=404, detail="技能不存在")
    name = (body.name if body.name is not None else row.name).strip()
    if not name:
        raise HTTPException(status_code=400, detail="技能名称不能为空")
    taken = await session.scalar(
        select(MarketSkill.id).where(
            MarketSkill.name == name, MarketSkill.id != row.id
        )
    )
    if taken is not None:
        raise HTTPException(
            status_code=409, detail=f"技能名称已存在：{name}"
        )
    row.name = name
    if body.description is not None:
        row.description = body.description
    await record_audit(
        session,
        user_id=user["id"],
        username=user["username"],
        action="market.skill.update",
        resource_type="market_skill",
        resource_id=row.id,
        detail={"name": name},
    )
    await session.commit()
    return {
        "skill": _skill_detail(request, row),
        "bound_agents": await _bound_agents(session, "skill", row),
    }


@router.get("/skills/{market_id}/files")
async def list_market_skill_files(
    market_id: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    row = await session.get(MarketSkill, market_id)
    if row is None:
        raise HTTPException(status_code=404, detail="技能不存在")
    try:
        root = _preview_root(request, row)
    except HTTPException as exc:
        return {"files": [], "total_bytes": 0, "error": str(exc.detail)}
    except Exception as exc:
        return {"files": [], "total_bytes": 0, "error": str(exc)}
    files: list[dict] = []
    total = 0
    for current, _dirs, names in os.walk(root):
        relative_dir = os.path.relpath(current, root).replace("\\", "/")
        if relative_dir != ".":
            files.append(
                {"path": relative_dir, "size": 0, "is_dir": True}
            )
        for name in names:
            if name == ".stamp":
                continue
            path = Path(current) / name
            size = path.stat().st_size
            total += size
            files.append(
                {
                    "path": path.relative_to(root).as_posix(),
                    "size": size,
                    "is_dir": False,
                }
            )
    files.sort(key=lambda item: item["path"])
    return {"files": files, "total_bytes": total, "error": None}


@router.get("/skills/{market_id}/file")
async def read_market_skill_file(
    market_id: str,
    path: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    row = await session.get(MarketSkill, market_id)
    if row is None:
        raise HTTPException(status_code=404, detail="技能不存在")
    try:
        root = _preview_root(request, row).resolve()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    raw = root / path
    if raw.is_symlink():
        raise HTTPException(status_code=400, detail="非法文件路径")
    target = raw.resolve()
    if target != root and root not in target.parents:
        raise HTTPException(status_code=400, detail="非法文件路径")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="文件不存在")
    size = target.stat().st_size
    data = target.read_bytes()
    truncated = len(data) > 256 * 1024
    if truncated:
        data = data[: 256 * 1024]
    binary = b"\x00" in data
    text = ""
    if not binary:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            if truncated:
                text = data.decode("utf-8", errors="replace")
            else:
                binary = True
    return {
        "path": path,
        "size": size,
        "truncated": truncated,
        "binary": binary,
        "content": text,
    }


@router.post("/skills/{market_id}/reupload")
async def reupload_market_skill(
    market_id: str,
    request: Request,
    file: UploadFile = File(...),
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    row = await session.get(MarketSkill, market_id)
    if row is None:
        raise HTTPException(status_code=404, detail="技能不存在")
    if row.source != "upload":
        raise HTTPException(
            status_code=400, detail="只有上传的技能支持重新上传"
        )
    try:
        fmt = archive_format(file.filename or "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    target = _write_archive(request, fmt)
    target.write_bytes(await file.read())
    try:
        validate_skill_archive(target, fmt)
    except ValueError as exc:
        target.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    old = (
        Path(request.app.state.settings.data_dir) / row.archive_path
        if row.archive_path
        else None
    )
    row.archive_path = _relative_archive(request, target)
    row.fmt = fmt
    shutil.rmtree(
        Path(request.app.state.settings.data_dir)
        / "market-skill-preview"
        / row.id,
        ignore_errors=True,
    )
    await record_audit(
        session,
        user_id=user["id"],
        username=user["username"],
        action="market.skill.reupload",
        resource_type="market_skill",
        resource_id=row.id,
        detail={"fmt": fmt},
    )
    await session.commit()
    if old is not None:
        old.unlink(missing_ok=True)
    return {"skill": _skill_detail(request, row)}


@router.post("/skills/{market_id}/sync")
async def sync_market_skill(
    market_id: str,
    request: Request,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    row = await session.get(MarketSkill, market_id)
    if row is None:
        raise HTTPException(status_code=404, detail="技能不存在")
    source = Path(request.app.state.settings.data_dir) / row.archive_path
    if not source.is_file():
        raise HTTPException(
            status_code=400, detail="市场技能文件已丢失，请重新上传或安装"
        )
    rows = (await session.execute(select(AgentSettings))).scalars().all()
    agents = 0
    updated = 0
    stale: list[Path] = []
    for settings_row in rows:
        preset = load_preset(settings_row)
        matched = _skill_matches(preset, row)
        if not matched:
            continue
        for skill in matched:
            target = _write_preset_archive(request, row.fmt)
            shutil.copy2(source, target)
            if skill.archive_path:
                stale.append(
                    Path(request.app.state.settings.data_dir)
                    / skill.archive_path
                )
            skill.archive_path = _relative_archive(request, target)
            skill.fmt = row.fmt
            skill.market_id = row.id
            skill.source = "market"
            updated += 1
        settings_row.config = preset.model_dump(mode="json")
        agents += 1
    await record_audit(
        session,
        user_id=user["id"],
        username=user["username"],
        action="market.skill.sync",
        resource_type="market_skill",
        resource_id=row.id,
        detail={"updated_agents": agents, "updated_skills": updated},
    )
    await session.commit()
    for path in stale:
        path.unlink(missing_ok=True)
    return {"updated_agents": agents, "updated_skills": updated}
```

- [ ] **Step 4: 运行测试确认通过**

Run: `cd backend && uv run pytest tests/test_admin_market.py -v`

Expected: 全部 PASS。

- [ ] **Step 5: 提交**

```bash
git add backend/src/agent_platform/api/admin_market.py backend/tests/test_admin_market.py
git commit -m "feat(admin): add skill market detail, preview and reupload"
```

---

### Task 6: JsonSchemaForm 组件

**Files:**
- Create: `admin-web/src/components/JsonSchemaForm.tsx`

**Interfaces:**
- Produces: `JsonSchema` 类型、`JsonSchemaForm({ schema, value, onChange, disabled })`、`initialArgs(schema)`、`missingRequired(schema, value)`。

- [ ] **Step 1: 实现组件**

```tsx
import { Input, InputNumber, Select, Switch } from 'antd';
import { useState } from 'react';

export interface JsonSchema {
  type?: string;
  title?: string;
  description?: string;
  properties?: Record<string, JsonSchema>;
  required?: string[];
  enum?: unknown[];
  default?: unknown;
  items?: JsonSchema;
}

interface Props {
  schema: JsonSchema;
  value: Record<string, unknown>;
  onChange: (value: Record<string, unknown>) => void;
  disabled?: boolean;
}

export function initialArgs(schema: JsonSchema): Record<string, unknown> {
  const result: Record<string, unknown> = {};
  for (const [key, prop] of Object.entries(schema.properties ?? {})) {
    if (prop.default !== undefined) result[key] = prop.default;
  }
  return result;
}

export function missingRequired(
  schema: JsonSchema,
  value: Record<string, unknown>,
): string[] {
  return (schema.required ?? []).filter((key) => {
    const current = value[key];
    return current === undefined || current === null || current === '';
  });
}

function JsonField({
  value,
  onChange,
  disabled,
}: {
  value: unknown;
  onChange: (value: unknown) => void;
  disabled?: boolean;
}) {
  const [text, setText] = useState(() =>
    JSON.stringify(value ?? null, null, 2),
  );
  return (
    <Input.TextArea
      rows={4}
      value={text}
      disabled={disabled}
      style={{ fontFamily: 'monospace' }}
      onChange={(event) => {
        setText(event.target.value);
        try {
          onChange(JSON.parse(event.target.value));
        } catch {
          // Keep the raw text until it becomes valid JSON.
        }
      }}
    />
  );
}

export function JsonSchemaForm({
  schema,
  value,
  onChange,
  disabled,
}: Props) {
  const properties = schema.properties ?? {};
  const required = new Set(schema.required ?? []);
  const set = (key: string, next: unknown) =>
    onChange({ ...value, [key]: next });

  if (Object.keys(properties).length === 0) {
    return <div style={{ color: '#6B6F76' }}>该工具没有参数。</div>;
  }

  return (
    <div style={{ display: 'grid', gap: 12 }}>
      {Object.entries(properties).map(([key, prop]) => {
        const label = `${prop.title ?? key}${required.has(key) ? ' *' : ''}`;
        const current = value[key];
        return (
          <div key={key}>
            <label
              style={{
                display: 'block',
                fontWeight: 500,
                marginBottom: 4,
              }}
            >
              {label}
            </label>
            {prop.enum ? (
              <Select
                style={{ width: '100%' }}
                disabled={disabled}
                value={current as string | undefined}
                options={prop.enum.map((item) => ({
                  value: item as string,
                  label: String(item),
                }))}
                onChange={(next) => set(key, next)}
              />
            ) : prop.type === 'boolean' ? (
              <Switch
                disabled={disabled}
                checked={Boolean(current)}
                onChange={(next) => set(key, next)}
              />
            ) : prop.type === 'number' || prop.type === 'integer' ? (
              <InputNumber
                style={{ width: '100%' }}
                disabled={disabled}
                value={current as number | undefined}
                onChange={(next) => set(key, next ?? undefined)}
              />
            ) : prop.type === 'object' || prop.type === 'array' ? (
              <JsonField
                value={current}
                disabled={disabled}
                onChange={(next) => set(key, next)}
              />
            ) : (
              <Input
                disabled={disabled}
                value={(current as string | undefined) ?? ''}
                onChange={(event) => set(key, event.target.value)}
              />
            )}
            {prop.description && (
              <div style={{ color: '#6B6F76', fontSize: 12, marginTop: 4 }}>
                {prop.description}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
```

- [ ] **Step 2: 构建验证**

Run: `cd admin-web && npm run build`

Expected: 通过（组件尚未被引用）。

- [ ] **Step 3: 提交**

```bash
git add admin-web/src/components/JsonSchemaForm.tsx
git commit -m "feat(admin): add JSON schema driven tool argument form"
```

---

### Task 7: MarketMCPDrawer

**Files:**
- Create: `admin-web/src/components/MarketMCPDrawer.tsx`

**Interfaces:**
- Consumes: `JsonSchemaForm`、`initialArgs`、`missingRequired`；后端 Task 4 接口。
- Produces: `<MarketMCPDrawer marketId onClose onChanged />`。

- [ ] **Step 1: 实现**

```tsx
import {
  Alert,
  Button,
  Collapse,
  Descriptions,
  Drawer,
  Form,
  Input,
  Modal,
  Segmented,
  Select,
  Space,
  Spin,
  Tabs,
  Tag,
  message,
} from 'antd';
import { useEffect, useMemo, useState } from 'react';

import { api, errorMessage } from '@/api/client';
import {
  JsonSchemaForm,
  initialArgs,
  missingRequired,
  type JsonSchema,
} from './JsonSchemaForm';

interface ToolItem {
  name: string;
  description: string;
  input_schema: JsonSchema;
  read_only: boolean;
  enabled: boolean;
}

interface MCPDetail {
  id: string;
  name: string;
  description: string;
  source: string;
  config: {
    name?: string;
    mcp_config?: {
      type?: string;
      command?: string;
      url?: string;
      args?: string[];
      env?: Record<string, string>;
      headers?: Record<string, string>;
    };
  };
  created_at?: string;
  updated_at?: string;
}

interface CallResult {
  ok: boolean;
  elapsed_ms: number;
  content: Array<Record<string, unknown>>;
  error: string | null;
  truncated: boolean;
}

function masked(value?: Record<string, string>) {
  return Object.fromEntries(
    Object.keys(value ?? {}).map((key) => [key, '••••']),
  );
}

export function MarketMCPDrawer({
  marketId,
  onClose,
  onChanged,
}: {
  marketId: string | null;
  onClose: () => void;
  onChanged: () => void;
}) {
  const [detail, setDetail] = useState<MCPDetail | null>(null);
  const [boundAgents, setBoundAgents] = useState(0);
  const [tools, setTools] = useState<ToolItem[]>([]);
  const [toolsError, setToolsError] = useState('');
  const [loadingTools, setLoadingTools] = useState(false);
  const [activeTab, setActiveTab] = useState('overview');
  const [revealed, setRevealed] = useState(false);
  const [selectedTool, setSelectedTool] = useState<string | undefined>();
  const [mode, setMode] = useState<'form' | 'json'>('form');
  const [args, setArgs] = useState<Record<string, unknown>>({});
  const [jsonText, setJsonText] = useState('{}');
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<CallResult | null>(null);
  const [editOpen, setEditOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [editForm] = Form.useForm();

  const currentTool = useMemo(
    () => tools.find((tool) => tool.name === selectedTool),
    [tools, selectedTool],
  );

  const loadDetail = async (id: string) => {
    const { data } = await api.get(`/api/admin/market/mcps/${id}`);
    setDetail(data.mcp);
    setBoundAgents(data.bound_agents ?? 0);
  };

  const loadTools = async (id: string, refresh = false) => {
    setLoadingTools(true);
    setToolsError('');
    try {
      const { data } = await api.get(
        `/api/admin/market/mcps/${id}/tools`,
        { params: refresh ? { refresh: true } : undefined },
      );
      setTools(data.tools ?? []);
      setToolsError(data.error ?? '');
    } catch (error) {
      setToolsError(errorMessage(error));
    } finally {
      setLoadingTools(false);
    }
  };

  useEffect(() => {
    if (!marketId) return;
    setDetail(null);
    setTools([]);
    setToolsError('');
    setResult(null);
    setSelectedTool(undefined);
    setActiveTab('overview');
    setRevealed(false);
    void loadDetail(marketId).catch((error) =>
      message.error(errorMessage(error)),
    );
    void loadTools(marketId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [marketId]);

  const selectTool = (name: string) => {
    const tool = tools.find((item) => item.name === name);
    const nextArgs = tool ? initialArgs(tool.input_schema) : {};
    setSelectedTool(name);
    setArgs(nextArgs);
    setJsonText(JSON.stringify(nextArgs, null, 2));
    setResult(null);
    setActiveTab('test');
  };

  const run = async () => {
    if (!marketId || !selectedTool) return;
    let payload = args;
    if (mode === 'json') {
      try {
        payload = JSON.parse(jsonText) as Record<string, unknown>;
      } catch {
        message.error('参数不是合法 JSON');
        return;
      }
    }
    const missing = missingRequired(
      currentTool?.input_schema ?? {},
      payload,
    );
    if (missing.length > 0) {
      message.error(`请填写必填参数：${missing.join('、')}`);
      return;
    }
    setRunning(true);
    setResult(null);
    try {
      const { data } = await api.post(
        `/api/admin/market/mcps/${marketId}/tools/${encodeURIComponent(
          selectedTool,
        )}/call`,
        { arguments: payload },
      );
      setResult(data);
    } catch (error) {
      setResult({
        ok: false,
        elapsed_ms: 0,
        content: [],
        error: errorMessage(error),
        truncated: false,
      });
    } finally {
      setRunning(false);
    }
  };

  const saveEdit = async () => {
    if (!marketId) return;
    const values = await editForm.validateFields();
    let config: unknown;
    try {
      config = JSON.parse(values.config);
    } catch {
      message.error('MCP 配置不是合法 JSON');
      return;
    }
    setSaving(true);
    try {
      await api.put(`/api/admin/market/mcps/${marketId}`, {
        name: values.name,
        description: values.description ?? '',
        config,
      });
      message.success('已保存');
      setEditOpen(false);
      await loadDetail(marketId);
      await loadTools(marketId, true);
      onChanged();
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setSaving(false);
    }
  };

  const sync = async () => {
    if (!marketId) return;
    setSyncing(true);
    try {
      const { data } = await api.post(
        `/api/admin/market/mcps/${marketId}/sync`,
      );
      message.success(
        `已同步 ${data.updated_agents} 个智能体、${data.updated_mcps} 个 MCP`,
      );
      onChanged();
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setSyncing(false);
    }
  };

  const config = detail?.config;
  const mcpConfig = config?.mcp_config;

  return (
    <Drawer
      title={`MCP 详情：${detail?.name ?? ''}`}
      width="min(880px, 100vw)"
      open={marketId !== null}
      onClose={onClose}
      extra={
        <Space>
          <Button onClick={() => setEditOpen(true)} disabled={!detail}>
            编辑
          </Button>
          <Button
            loading={syncing}
            onClick={() => void sync()}
            disabled={!detail}
          >
            同步到已绑定智能体
          </Button>
        </Space>
      }
    >
      {!detail ? (
        <Spin />
      ) : (
        <Tabs
          activeKey={activeTab}
          onChange={setActiveTab}
          items={[
            {
              key: 'overview',
              label: '概览',
              children: (
                <>
                  <Descriptions column={1} size="small" bordered>
                    <Descriptions.Item label="名称">
                      {detail.name}
                    </Descriptions.Item>
                    <Descriptions.Item label="来源">
                      {detail.source === 'hub' ? 'Hub' : '手动'}
                    </Descriptions.Item>
                    <Descriptions.Item label="描述">
                      {detail.description || '—'}
                    </Descriptions.Item>
                    <Descriptions.Item label="绑定智能体">
                      {boundAgents}
                    </Descriptions.Item>
                    <Descriptions.Item label="类型">
                      {mcpConfig?.type ?? '—'}
                    </Descriptions.Item>
                    <Descriptions.Item label="命令/地址">
                      {mcpConfig?.command ?? mcpConfig?.url ?? '—'}
                    </Descriptions.Item>
                    <Descriptions.Item label="参数">
                      {mcpConfig?.args?.length
                        ? mcpConfig.args.join(' ')
                        : '—'}
                    </Descriptions.Item>
                    <Descriptions.Item label="环境变量">
                      <pre style={{ margin: 0 }}>
                        {JSON.stringify(
                          revealed
                            ? mcpConfig?.env ?? {}
                            : masked(mcpConfig?.env),
                          null,
                          2,
                        )}
                      </pre>
                    </Descriptions.Item>
                    <Descriptions.Item label="请求头">
                      <pre style={{ margin: 0 }}>
                        {JSON.stringify(
                          revealed
                            ? mcpConfig?.headers ?? {}
                            : masked(mcpConfig?.headers),
                          null,
                          2,
                        )}
                      </pre>
                    </Descriptions.Item>
                  </Descriptions>
                  <Button
                    size="small"
                    style={{ marginTop: 12 }}
                    onClick={() => setRevealed((value) => !value)}
                  >
                    {revealed ? '隐藏敏感配置' : '显示敏感配置'}
                  </Button>
                </>
              ),
            },
            {
              key: 'tools',
              label: `工具（${tools.length}）`,
              children: (
                <>
                  <Space style={{ marginBottom: 12 }}>
                    <Button
                      size="small"
                      loading={loadingTools}
                      onClick={() =>
                        marketId && void loadTools(marketId, true)
                      }
                    >
                      刷新
                    </Button>
                  </Space>
                  {toolsError && (
                    <Alert
                      type="error"
                      showIcon
                      message="工具加载失败"
                      description={toolsError}
                      action={
                        <Button
                          size="small"
                          onClick={() =>
                            marketId && void loadTools(marketId, true)
                          }
                        >
                          重试
                        </Button>
                      }
                      style={{ marginBottom: 12 }}
                    />
                  )}
                  <Collapse
                    items={tools.map((tool) => ({
                      key: tool.name,
                      label: (
                        <Space>
                          <span>{tool.name}</span>
                          {tool.read_only && <Tag>只读</Tag>}
                        </Space>
                      ),
                      children: (
                        <>
                          <p>{tool.description || '无描述'}</p>
                          <pre
                            style={{
                              background: '#F7F8F9',
                              padding: 12,
                              borderRadius: 8,
                              overflow: 'auto',
                            }}
                          >
                            {JSON.stringify(tool.input_schema, null, 2)}
                          </pre>
                          <Button
                            size="small"
                            type="primary"
                            onClick={() => selectTool(tool.name)}
                          >
                            去测试
                          </Button>
                        </>
                      ),
                    }))}
                  />
                </>
              ),
            },
            {
              key: 'test',
              label: '调用测试',
              children: (
                <>
                  <Space style={{ marginBottom: 12 }} wrap>
                    <Select
                      style={{ width: 280 }}
                      placeholder="选择工具"
                      value={selectedTool}
                      options={tools.map((tool) => ({
                        value: tool.name,
                        label: tool.name,
                      }))}
                      onChange={selectTool}
                    />
                    <Segmented
                      value={mode}
                      onChange={(value) => {
                        const next = value as 'form' | 'json';
                        if (next === 'json') {
                          setJsonText(JSON.stringify(args, null, 2));
                        } else {
                          try {
                            setArgs(
                              JSON.parse(jsonText) as Record<
                                string,
                                unknown
                              >,
                            );
                          } catch {
                            message.error('JSON 非法，无法切换到表单');
                            return;
                          }
                        }
                        setMode(next);
                      }}
                      options={[
                        { value: 'form', label: '自动表单' },
                        { value: 'json', label: '原始 JSON' },
                      ]}
                    />
                    <Button
                      type="primary"
                      loading={running}
                      disabled={!selectedTool}
                      onClick={() => void run()}
                    >
                      执行
                    </Button>
                  </Space>
                  {!selectedTool ? (
                    <Alert
                      type="info"
                      showIcon
                      message="请先选择一个工具"
                    />
                  ) : mode === 'form' ? (
                    <JsonSchemaForm
                      key={selectedTool}
                      schema={currentTool?.input_schema ?? {}}
                      value={args}
                      onChange={setArgs}
                    />
                  ) : (
                    <Input.TextArea
                      rows={10}
                      value={jsonText}
                      onChange={(event) => setJsonText(event.target.value)}
                      style={{ fontFamily: 'monospace' }}
                    />
                  )}
                  {result && (
                    <div style={{ marginTop: 16 }}>
                      <Space style={{ marginBottom: 8 }}>
                        <Tag color={result.ok ? 'green' : 'red'}>
                          {result.ok ? '成功' : '失败'}
                        </Tag>
                        <span>{result.elapsed_ms} ms</span>
                        {result.truncated && <Tag>结果已截断</Tag>}
                      </Space>
                      {result.error && (
                        <Alert
                          type="error"
                          showIcon
                          message={result.error}
                          style={{ marginBottom: 8 }}
                        />
                      )}
                      <pre
                        style={{
                          background: '#F7F8F9',
                          padding: 12,
                          borderRadius: 8,
                          maxHeight: 360,
                          overflow: 'auto',
                        }}
                      >
                        {JSON.stringify(result.content, null, 2)}
                      </pre>
                    </div>
                  )}
                </>
              ),
            },
          ]}
        />
      )}

      <Modal
        title="编辑 MCP"
        open={editOpen}
        onOk={() => void saveEdit()}
        confirmLoading={saving}
        onCancel={() => setEditOpen(false)}
        width={680}
        destroyOnClose
        afterOpenChange={(open) => {
          if (open && detail) {
            editForm.setFieldsValue({
              name: detail.name,
              description: detail.description,
              config: JSON.stringify(detail.config, null, 2),
            });
          }
        }}
      >
        <Form form={editForm} layout="vertical">
          <Form.Item
            name="name"
            label="名称"
            rules={[{ required: true, message: '请填写名称' }]}
          >
            <Input />
          </Form.Item>
          <Form.Item name="description" label="描述">
            <Input />
          </Form.Item>
          <Form.Item
            name="config"
            label="MCP 配置（JSON）"
            rules={[{ required: true, message: '请填写配置' }]}
          >
            <Input.TextArea
              rows={14}
              style={{ fontFamily: 'monospace' }}
            />
          </Form.Item>
        </Form>
      </Modal>
    </Drawer>
  );
}
```

- [ ] **Step 2: 构建验证**

Run: `cd admin-web && npm run build`

Expected: 通过。

- [ ] **Step 3: 提交**

```bash
git add admin-web/src/components/MarketMCPDrawer.tsx
git commit -m "feat(admin): add MCP market detail drawer"
```

---

### Task 8: MarketSkillDrawer

**Files:**
- Create: `admin-web/src/components/MarketSkillDrawer.tsx`

**Interfaces:**
- Consumes: 后端 Task 5 接口。
- Produces: `<MarketSkillDrawer marketId onClose onChanged />`。

- [ ] **Step 1: 实现**

```tsx
import {
  Alert,
  Button,
  Descriptions,
  Drawer,
  Form,
  Input,
  Modal,
  Space,
  Spin,
  Tabs,
  Tag,
  Tree,
  Upload,
  message,
} from 'antd';
import type { UploadFile } from 'antd/es/upload/interface';
import { useEffect, useMemo, useState } from 'react';

import { api, errorMessage } from '@/api/client';

interface SkillFile {
  path: string;
  size: number;
  is_dir: boolean;
}

interface SkillDetail {
  id: string;
  name: string;
  description: string;
  source: 'upload' | 'hub';
  version?: string | null;
  fmt?: string;
  archive_size?: number;
  created_at?: string;
}

interface FileContent {
  path: string;
  size: number;
  truncated: boolean;
  binary: boolean;
  content: string;
}

interface TreeNode {
  title: string;
  key: string;
  isLeaf?: boolean;
  children?: TreeNode[];
}

function buildTree(files: SkillFile[]): TreeNode[] {
  const root: TreeNode[] = [];
  const index = new Map<string, TreeNode>();
  for (const file of files) {
    const parts = file.path.split('/');
    let current = root;
    let prefix = '';
    parts.forEach((part, position) => {
      prefix = prefix ? `${prefix}/${part}` : part;
      let node = index.get(prefix);
      if (!node) {
        node = {
          title: part,
          key: prefix,
          isLeaf: position === parts.length - 1 && !file.is_dir,
          children: [],
        };
        index.set(prefix, node);
        current.push(node);
      }
      if (!node.children) node.children = [];
      current = node.children;
    });
  }
  return root;
}

export function MarketSkillDrawer({
  marketId,
  onClose,
  onChanged,
}: {
  marketId: string | null;
  onClose: () => void;
  onChanged: () => void;
}) {
  const [detail, setDetail] = useState<SkillDetail | null>(null);
  const [boundAgents, setBoundAgents] = useState(0);
  const [files, setFiles] = useState<SkillFile[]>([]);
  const [filesError, setFilesError] = useState('');
  const [activeTab, setActiveTab] = useState('overview');
  const [selectedPath, setSelectedPath] = useState('');
  const [content, setContent] = useState<FileContent | null>(null);
  const [loadingFile, setLoadingFile] = useState(false);
  const [editOpen, setEditOpen] = useState(false);
  const [reuploadOpen, setReuploadOpen] = useState(false);
  const [fileList, setFileList] = useState<UploadFile[]>([]);
  const [saving, setSaving] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [editForm] = Form.useForm();

  const treeData = useMemo(() => buildTree(files), [files]);

  const loadDetail = async (id: string) => {
    const { data } = await api.get(`/api/admin/market/skills/${id}`);
    setDetail(data.skill);
    setBoundAgents(data.bound_agents ?? 0);
  };

  const loadFiles = async (id: string) => {
    try {
      const { data } = await api.get(
        `/api/admin/market/skills/${id}/files`,
      );
      setFiles(data.files ?? []);
      setFilesError(data.error ?? '');
    } catch (error) {
      setFilesError(errorMessage(error));
    }
  };

  useEffect(() => {
    if (!marketId) return;
    setDetail(null);
    setFiles([]);
    setFilesError('');
    setSelectedPath('');
    setContent(null);
    setActiveTab('overview');
    void loadDetail(marketId).catch((error) =>
      message.error(errorMessage(error)),
    );
    void loadFiles(marketId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [marketId]);

  const openFile = async (path: string) => {
    if (!marketId) return;
    setSelectedPath(path);
    setLoadingFile(true);
    try {
      const { data } = await api.get(
        `/api/admin/market/skills/${marketId}/file`,
        { params: { path } },
      );
      setContent(data);
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setLoadingFile(false);
    }
  };

  const saveEdit = async () => {
    if (!marketId) return;
    const values = await editForm.validateFields();
    setSaving(true);
    try {
      await api.put(`/api/admin/market/skills/${marketId}`, {
        name: values.name,
        description: values.description ?? '',
      });
      message.success('已保存');
      setEditOpen(false);
      await loadDetail(marketId);
      onChanged();
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setSaving(false);
    }
  };

  const reupload = async () => {
    if (!marketId) return;
    const file = fileList[0]?.originFileObj;
    if (!file) {
      message.error('请选择技能压缩包');
      return;
    }
    const body = new FormData();
    body.append('file', file);
    setSaving(true);
    try {
      await api.post(
        `/api/admin/market/skills/${marketId}/reupload`,
        body,
      );
      message.success('已重新上传');
      setReuploadOpen(false);
      setFileList([]);
      setContent(null);
      setSelectedPath('');
      await loadDetail(marketId);
      await loadFiles(marketId);
      onChanged();
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setSaving(false);
    }
  };

  const sync = async () => {
    if (!marketId) return;
    setSyncing(true);
    try {
      const { data } = await api.post(
        `/api/admin/market/skills/${marketId}/sync`,
      );
      message.success(
        `已同步 ${data.updated_agents} 个智能体、${data.updated_skills} 个技能`,
      );
      onChanged();
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setSyncing(false);
    }
  };

  return (
    <Drawer
      title={`技能详情：${detail?.name ?? ''}`}
      width="min(880px, 100vw)"
      open={marketId !== null}
      onClose={onClose}
      extra={
        <Space>
          <Button onClick={() => setEditOpen(true)} disabled={!detail}>
            编辑
          </Button>
          {detail?.source === 'upload' && (
            <Button onClick={() => setReuploadOpen(true)}>
              重新上传
            </Button>
          )}
          <Button
            loading={syncing}
            onClick={() => void sync()}
            disabled={!detail}
          >
            同步到已绑定智能体
          </Button>
        </Space>
      }
    >
      {!detail ? (
        <Spin />
      ) : (
        <Tabs
          activeKey={activeTab}
          onChange={setActiveTab}
          items={[
            {
              key: 'overview',
              label: '概览',
              children: (
                <Descriptions column={1} size="small" bordered>
                  <Descriptions.Item label="名称">
                    {detail.name}
                  </Descriptions.Item>
                  <Descriptions.Item label="来源">
                    <Tag color={detail.source === 'hub' ? 'blue' : 'green'}>
                      {detail.source === 'hub' ? '社区' : '上传'}
                    </Tag>
                  </Descriptions.Item>
                  <Descriptions.Item label="版本">
                    {detail.version ? `v${detail.version}` : '—'}
                  </Descriptions.Item>
                  <Descriptions.Item label="描述">
                    {detail.description || '—'}
                  </Descriptions.Item>
                  <Descriptions.Item label="格式">
                    {detail.fmt ?? '—'}
                  </Descriptions.Item>
                  <Descriptions.Item label="压缩包大小">
                    {detail.archive_size
                      ? `${Math.round(detail.archive_size / 1024)} KB`
                      : '—'}
                  </Descriptions.Item>
                  <Descriptions.Item label="文件数">
                    {files.filter((file) => !file.is_dir).length}
                  </Descriptions.Item>
                  <Descriptions.Item label="绑定智能体">
                    {boundAgents}
                  </Descriptions.Item>
                </Descriptions>
              ),
            },
            {
              key: 'files',
              label: '文件',
              children: (
                <>
                  {filesError && (
                    <Alert
                      type="error"
                      showIcon
                      message="文件加载失败"
                      description={filesError}
                      action={
                        <Button
                          size="small"
                          onClick={() =>
                            marketId && void loadFiles(marketId)
                          }
                        >
                          重试
                        </Button>
                      }
                      style={{ marginBottom: 12 }}
                    />
                  )}
                  <div
                    style={{
                      display: 'grid',
                      gridTemplateColumns: '280px 1fr',
                      gap: 16,
                      minHeight: 320,
                    }}
                  >
                    <Tree
                      treeData={treeData}
                      onSelect={(keys, info) => {
                        if (info.node.isLeaf) {
                          void openFile(String(keys[0]));
                        }
                      }}
                    />
                    <div>
                      {!selectedPath ? (
                        <div style={{ color: '#6B6F76' }}>
                          选择左侧文件查看内容
                        </div>
                      ) : loadingFile ? (
                        <Spin />
                      ) : content?.binary ? (
                        <Alert
                          type="info"
                          showIcon
                          message="二进制文件，不展示内容"
                          description={`${selectedPath} · ${content.size} 字节`}
                        />
                      ) : (
                        <>
                          <Space style={{ marginBottom: 8 }}>
                            <strong>{selectedPath}</strong>
                            <span style={{ color: '#6B6F76' }}>
                              {content?.size ?? 0} 字节
                            </span>
                            {content?.truncated && <Tag>已截断</Tag>}
                          </Space>
                          <pre
                            style={{
                              background: '#F7F8F9',
                              padding: 12,
                              borderRadius: 8,
                              maxHeight: 420,
                              overflow: 'auto',
                              whiteSpace: 'pre-wrap',
                            }}
                          >
                            {content?.content}
                          </pre>
                        </>
                      )}
                    </div>
                  </div>
                </>
              ),
            },
          ]}
        />
      )}

      <Modal
        title="编辑技能"
        open={editOpen}
        onOk={() => void saveEdit()}
        confirmLoading={saving}
        onCancel={() => setEditOpen(false)}
        destroyOnClose
        afterOpenChange={(open) => {
          if (open && detail) {
            editForm.setFieldsValue({
              name: detail.name,
              description: detail.description,
            });
          }
        }}
      >
        <Form form={editForm} layout="vertical">
          <Form.Item
            name="name"
            label="名称"
            rules={[{ required: true, message: '请填写名称' }]}
          >
            <Input />
          </Form.Item>
          <Form.Item name="description" label="描述">
            <Input />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title="重新上传技能压缩包"
        open={reuploadOpen}
        onOk={() => void reupload()}
        confirmLoading={saving}
        onCancel={() => setReuploadOpen(false)}
        destroyOnClose
      >
        <Alert
          type="info"
          showIcon
          message="名称保持不变，新压缩包会替换旧文件"
          style={{ marginBottom: 12 }}
        />
        <Upload
          accept=".zip,.tar,.tar.gz,.tgz"
          maxCount={1}
          fileList={fileList}
          beforeUpload={() => false}
          onChange={({ fileList: next }) => setFileList(next)}
        >
          <Button>选择压缩包</Button>
        </Upload>
      </Modal>
    </Drawer>
  );
}
```

- [ ] **Step 2: 构建验证**

Run: `cd admin-web && npm run build`

Expected: 通过。

- [ ] **Step 3: 提交**

```bash
git add admin-web/src/components/MarketSkillDrawer.tsx
git commit -m "feat(admin): add skill market detail drawer"
```

---

### Task 9: 用户管理编辑与删除

**Files:**
- Modify: `admin-web/src/pages/UsersPage.tsx`

**Interfaces:**
- Consumes: `PATCH /api/admin/users/{id}`、`DELETE /api/admin/users/{id}`；`storedUser()`。
- Produces: 编辑 Modal、删除确认 Modal、操作列"更多"下拉。

- [ ] **Step 1: 实现**

在导入中增加：

```tsx
import { MoreOutlined, PlusOutlined } from '@ant-design/icons';
import { Dropdown, Select } from 'antd';
import type { MenuProps } from 'antd';
import { api, errorMessage, storedUser } from '@/api/client';
```

新增状态与表单：

```tsx
  const [editUser, setEditUser] = useState<AdminUser | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<AdminUser | null>(null);
  const [editForm] = Form.useForm();
  const [deleteForm] = Form.useForm();
  const me = storedUser();
```

新增处理函数：

```tsx
  const openEdit = (user: AdminUser) => {
    setEditUser(user);
  };

  const moreItems = (user: AdminUser): MenuProps['items'] => [
    { key: 'edit', label: '编辑' },
    { key: 'password', label: '重置密码' },
    {
      key: 'toggle',
      label: user.status === 'active' ? '禁用' : '启用',
    },
    { type: 'divider' },
    {
      key: 'delete',
      label: '删除',
      danger: true,
      disabled: user.id === me?.id,
    },
  ];

  const saveEdit = async () => {
    if (!editUser) return;
    const values = await editForm.validateFields();
    try {
      await api.patch(`/api/admin/users/${editUser.id}`, values);
      message.success('已保存');
      setEditUser(null);
      await load();
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const confirmDelete = async () => {
    if (!deleteTarget) return;
    const values = await deleteForm.validateFields();
    if (values.confirm_name !== deleteTarget.username) {
      message.error('输入的用户名不匹配');
      return;
    }
    try {
      await api.delete(`/api/admin/users/${deleteTarget.id}`);
      message.success('用户已删除');
      setDeleteTarget(null);
      deleteForm.resetFields();
      await load();
    } catch (error) {
      message.error(errorMessage(error));
    }
  };
```

把操作列替换为：

```tsx
    {
      title: '操作',
      key: 'actions',
      width: 160,
      fixed: 'right',
      render: (_, user) => (
        <Space>
          <Button
            size="small"
            aria-label={`分配智能体：${user.username}`}
            onClick={() => openAssign(user)}
          >
            分配智能体
          </Button>
          <Dropdown
            menu={{
              items: moreItems(user),
              onClick: ({ key }) => {
                if (key === 'edit') openEdit(user);
                else if (key === 'password') setPasswordUser(user);
                else if (key === 'toggle') void toggleStatus(user);
                else if (key === 'delete') {
                  setDeleteTarget(user);
                }
              },
            }}
          >
            <Button
              size="small"
              icon={<MoreOutlined />}
              aria-label={`更多操作：${user.username}`}
            />
          </Dropdown>
        </Space>
      ),
    },
```

在页面末尾、现有 Modal 之后增加：

```tsx
      <Modal
        title={`编辑用户：${editUser?.username ?? ''}`}
        open={editUser !== null}
        onOk={() => void saveEdit()}
        onCancel={() => setEditUser(null)}
        destroyOnClose
        afterOpenChange={(open) => {
          if (open && editUser) {
            editForm.setFieldsValue({
              display_name: editUser.display_name,
              role: editUser.role,
              status: editUser.status,
            });
          }
        }}
      >
        <Form form={editForm} layout="vertical">
          <Form.Item name="display_name" label="显示名">
            <Input />
          </Form.Item>
          <Form.Item name="role" label="角色">
            <Select
              options={[
                { value: 'user', label: 'user' },
                { value: 'admin', label: 'admin' },
              ]}
            />
          </Form.Item>
          <Form.Item name="status" label="状态">
            <Select
              options={[
                { value: 'active', label: '启用' },
                { value: 'disabled', label: '禁用' },
              ]}
            />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={`删除用户：${deleteTarget?.username ?? ''}`}
        open={deleteTarget !== null}
        okText="删除"
        okButtonProps={{ danger: true }}
        onOk={() => void confirmDelete()}
        onCancel={() => setDeleteTarget(null)}
        destroyOnClose
        afterOpenChange={(open) => {
          if (open) deleteForm.resetFields();
        }}
      >
        <Alert
          type="warning"
          showIcon
          message="删除不可恢复"
          description="该用户的智能体分配、会话、空间与轨迹会一并删除。"
          style={{ marginBottom: 12 }}
        />
        <Form form={deleteForm} layout="vertical">
          <Form.Item
            name="confirm_name"
            label={`输入用户名 ${deleteTarget?.username ?? ''} 确认`}
            rules={[{ required: true, message: '请输入用户名' }]}
          >
            <Input autoComplete="off" />
          </Form.Item>
        </Form>
      </Modal>
```

- [ ] **Step 2: 构建验证**

Run: `cd admin-web && npm run build`

Expected: 通过。

- [ ] **Step 3: 手动验证**

启动管理端后：编辑一个用户 → 保存 → 行内显示新值；删除一个普通用户 → 输入用户名 → 列表消失；删除自己时菜单项禁用。

- [ ] **Step 4: 提交**

```bash
git add admin-web/src/pages/UsersPage.tsx
git commit -m "feat(admin): add user edit and hard delete actions"
```

---

### Task 10: 市场页面接入 Drawer 与最终验证

**Files:**
- Modify: `admin-web/src/pages/MarketMCPPage.tsx`
- Modify: `admin-web/src/pages/MarketSkillsPage.tsx`

**Interfaces:**
- Consumes: Task 7 的 `MarketMCPDrawer`、Task 8 的 `MarketSkillDrawer`。

- [ ] **Step 1: MCP 页面接入**

在 `MarketMCPPage.tsx` 增加：

```tsx
import { MarketMCPDrawer } from '@/components/MarketMCPDrawer';
```

状态：

```tsx
  const [drawerId, setDrawerId] = useState<string | null>(null);
```

名称列改为可点击：

```tsx
    {
      title: '名称',
      dataIndex: 'name',
      render: (name: string, row) => (
        <Button type="link" onClick={() => setDrawerId(row.id)}>
          {name}
        </Button>
      ),
    },
```

操作列改为"详情 / 删除"：

```tsx
      render: (_, row) => (
        <Space>
          <Button size="small" onClick={() => setDrawerId(row.id)}>
            详情
          </Button>
          <Popconfirm
            title="从市场移除？已绑定该 MCP 的智能体不受影响。"
            onConfirm={() => void remove(row)}
          >
            <Button size="small" danger icon={<DeleteOutlined />} />
          </Popconfirm>
        </Space>
      ),
```

在 `</Card>` 前增加：

```tsx
      <MarketMCPDrawer
        marketId={drawerId}
        onClose={() => setDrawerId(null)}
        onChanged={load}
      />
```

- [ ] **Step 2: 技能页面接入**

在 `MarketSkillsPage.tsx` 增加：

```tsx
import { MarketSkillDrawer } from '@/components/MarketSkillDrawer';
```

状态与名称列：

```tsx
  const [drawerId, setDrawerId] = useState<string | null>(null);
```

```tsx
    {
      title: '名称',
      dataIndex: 'name',
      render: (name: string, row) => (
        <Button type="link" onClick={() => setDrawerId(row.id)}>
          {name}
        </Button>
      ),
    },
```

操作列改为"详情 / 删除"：

```tsx
      render: (_, row) => (
        <Space>
          <Button size="small" onClick={() => setDrawerId(row.id)}>
            详情
          </Button>
          <Popconfirm
            title="从市场移除？已绑定该技能的智能体不受影响。"
            onConfirm={() => void remove(row)}
          >
            <Button size="small" danger icon={<DeleteOutlined />} />
          </Popconfirm>
        </Space>
      ),
```

在 `</Card>` 前增加：

```tsx
      <MarketSkillDrawer
        marketId={drawerId}
        onClose={() => setDrawerId(null)}
        onChanged={load}
      />
```

- [ ] **Step 3: 最终构建**

Run: `cd admin-web && npm run build`

Expected: PASS。

- [ ] **Step 4: 后端全量测试**

Run: `cd backend && uv run pytest -v`

Expected: 全部 PASS。

- [ ] **Step 5: 手动验收**

1. 用户：编辑角色/状态 → 保存；删除普通用户 → 输入用户名 → 成功；删除自己入口禁用。
2. MCP：打开详情 → 工具加载 → 调用测试 → 看到结果；编辑配置 → 保存 → 重新打开生效；同步 → 提示数量。
3. 技能：打开详情 → 浏览 `SKILL.md` → 重新上传 → 内容变化；Hub 来源不显示"重新上传"。
4. 同步：编辑市场条目 → 点同步 → 提示更新数量。

- [ ] **Step 6: 提交**

```bash
git add admin-web/src/pages/MarketMCPPage.tsx admin-web/src/pages/MarketSkillsPage.tsx
git commit -m "feat(admin): wire market detail drawers into market pages"
```

---

## Self-Review

- **Spec coverage**：用户编辑/硬删除（Task 2、9）；MCP 编辑/详情/工具/调用/同步（Task 4、7）；技能编辑/详情/文件/重传/同步（Task 5、8）；市场引用（Task 1）；安全解压（Task 3）；前端表单（Task 6）；页面接入（Task 10）。
- **Placeholder scan**：无 TBD/TODO；每个代码步骤都给出实际实现。
- **Type consistency**：`mcp_market_refs`、`market_id`、`_mcp_session`、`_mcp_matches`、`_skill_matches`、`extract_archive` 在任务间命名一致。
- **已知风险**：测试中的 `SessionRecord` 构造参数可能需要按实际 SDK 调整；若失败，改用 HTTP 创建会话（Task 2 已注明）。
