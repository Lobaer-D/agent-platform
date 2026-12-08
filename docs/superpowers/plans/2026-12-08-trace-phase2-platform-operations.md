# 对话追踪 Phase 2（平台操作时间线）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在管理端「对话追踪」详情中增加「平台操作」时间线：展示一次会话期间该用户触发的聊天提交、会话增删、空间操作、文件写入、MCP/技能变更等平台操作，并按精确/时间窗口标明关联方式。

**Architecture:** 扩展现有 ASGI `AuditMiddleware`：对少数路由缓冲请求体或读取 query/path，提取 `session_id`/`agent_id` 写入 `platform_audit_logs`（该列 Phase 1 已加）。平台自己的路由（会话创建、空间增删改）显式调用 `write_audit`。新增只读接口 `GET /api/admin/traces/sessions/{id}/operations`，先按 `session_id` 精确匹配，再按「同用户 + 会话时间窗 + session_id IS NULL」做时间窗口关联，最多返回 500 条。管理端详情区新增第三个 Tab 渲染时间线。

**Tech Stack:** Python 3.11+, FastAPI/Starlette ASGI middleware, SQLAlchemy 2 async, AgentScope 2.0.12, React 19 + Ant Design 5 + TypeScript。

## Global Constraints

- 平台时间戳一律 naive UTC（`utcnow`）；审计写入失败不得影响请求（现有 `asyncio.create_task` 语义保持，显式埋点用 try/except 记日志）。
- 所有 traces 接口仅管理员（`require_admin`）；`trace.view` 审计只覆盖消息内容接口，metadata/operations 接口不审计。
- 不新增 npm / pip 依赖；管理端只用 Ant Design。
- `session_id` 必须写入 `AuditLog.session_id` 列；`agent_id`、`path` 等放 `detail` JSON。
- 时间窗口关联规则：`session_id IS NULL AND user_id == 目标用户 AND created_at BETWEEN session.created_at AND (session.updated_at 或 deleted_at) + 5 分钟`。
- v1 operations 不分页：最多返回 500 条，超出时 `total` 为真实总数、`items` 截断并返回 `truncated: true`。
- 每个任务结束提交；提交信息以 `Co-Authored-By: Claude Code <noreply@anthropic.com>` 结尾。

---

### Task 1: TraceService 会话边界与操作查询

**Files:**
- Modify: `backend/src/agent_platform/trace/service.py`
- Test: `backend/tests/test_trace_operations.py`

**Interfaces:**
- Consumes: `ArchiveStore.get_session`、`_find_live`（已有）、`AuditLog`。
- Produces:
  - `async def session_bounds(self, *, user_id: str, session_id: str, agent_id: str | None = None) -> dict | None` —— 返回 `{"source": "live"|"archived", "created_at": datetime, "ended_at": datetime}`；`ended_at` 在线取 `updated_at`，归档取 `deleted_at`；不存在返回 `None`。
  - `async def list_operations(self, *, user_id: str, session_id: str, agent_id: str | None = None) -> dict` —— 返回 `{"items": [...], "total": int, "truncated": bool}`，item 为 `{"id", "action", "resource_type", "resource_id", "detail", "session_id", "correlation", "created_at"}`（`created_at` ISO 字符串，升序）。

- [ ] **Step 1: 写失败测试**

在 `backend/tests/test_trace_operations.py` 新建：

```python
from datetime import timedelta

from agent_platform.db.models import AuditLog, utcnow
from tests.test_trace_api import _seed_session, _setup


async def test_operations_exact_and_window(client, app):
    token, user_id, agent_id = await _setup(client, app)
    session_id = await _seed_session(app, user_id, agent_id)
    now = utcnow()
    async with app.state.platform_session_factory() as session:
        session.add_all([
            AuditLog(
                id="e" * 32,
                user_id=user_id,
                username_snapshot="traceuser",
                action="chat.submit",
                resource_type="session",
                session_id=session_id,
                created_at=now,
            ),
            AuditLog(
                id="f" * 32,
                user_id=user_id,
                username_snapshot="traceuser",
                action="login",
                resource_type="user",
                created_at=now - timedelta(days=30),
            ),
        ])
        await session.commit()

    resp = await client.get(
        f"/api/admin/traces/sessions/{session_id}/operations",
        headers={"Authorization": f"Bearer {token}"},
        params={"user_id": user_id},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    actions = {item["action"]: item["correlation"] for item in body["items"]}
    assert actions["chat.submit"] == "session"
    assert "login" not in actions
    assert body["truncated"] is False


async def test_operations_time_window_is_bounded(client, app):
    token, user_id, agent_id = await _setup(client, app)
    session_id = await _seed_session(app, user_id, agent_id)
    old = utcnow() - timedelta(days=2)
    async with app.state.platform_session_factory() as session:
        session.add(
            AuditLog(
                id="g" * 32,
                user_id=user_id,
                username_snapshot="traceuser",
                action="space.delete",
                resource_type="space",
                detail={"agent_id": agent_id},
                created_at=old,
            )
        )
        await session.commit()

    resp = await client.get(
        f"/api/admin/traces/sessions/{session_id}/operations",
        headers={"Authorization": f"Bearer {token}"},
        params={"user_id": user_id},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["items"] == []
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backend && PYTHONPATH=backend/src .venv/Scripts/python.exe -m pytest tests/test_trace_operations.py -q`
Expected: FAIL（404，路由不存在）。

- [ ] **Step 3: 实现 session_bounds 与 list_operations**

在 `TraceService` 中新增（复用现有 `_find_live` / `_archive` / `_session_factory`）：

```python
    async def session_bounds(
        self,
        *,
        user_id: str,
        session_id: str,
        agent_id: str | None = None,
    ) -> dict | None:
        record = await self._find_live(user_id, session_id, agent_id)
        if record is not None:
            return {
                "source": "live",
                "created_at": record.created_at,
                "ended_at": record.updated_at or record.created_at,
            }
        row = await self._archive.get_session(
            session_id, user_id, agent_id
        )
        if row is None:
            return None
        return {
            "source": "archived",
            "created_at": row.created_at,
            "ended_at": row.deleted_at or row.updated_at,
        }

    async def list_operations(
        self,
        *,
        user_id: str,
        session_id: str,
        agent_id: str | None = None,
    ) -> dict:
        bounds = await self.session_bounds(
            user_id=user_id, session_id=session_id, agent_id=agent_id
        )
        if bounds is None:
            raise KeyError(session_id)
        window_start = bounds["created_at"]
        window_end = bounds["ended_at"] + timedelta(minutes=5)
        exact_stmt = (
            select(AuditLog)
            .where(AuditLog.session_id == session_id)
            .order_by(AuditLog.created_at)
        )
        window_stmt = (
            select(AuditLog)
            .where(
                AuditLog.session_id.is_(None),
                AuditLog.user_id == user_id,
                AuditLog.created_at >= window_start,
                AuditLog.created_at <= window_end,
            )
            .order_by(AuditLog.created_at)
        )
        async with self._session_factory() as db:
            exact = (await db.execute(exact_stmt)).scalars().all()
            windowed = (await db.execute(window_stmt)).scalars().all()
        items = [
            _operation_item(row, "session") for row in exact
        ] + [
            _operation_item(row, "time_window") for row in windowed
        ]
        items.sort(key=lambda item: item["created_at"])
        total = len(items)
        return {
            "items": items[:500],
            "total": total,
            "truncated": total > 500,
        }
```

模块底部新增：

```python
def _operation_item(row: AuditLog, correlation: str) -> dict[str, Any]:
    return {
        "id": row.id,
        "action": row.action,
        "resource_type": row.resource_type,
        "resource_id": row.resource_id,
        "detail": row.detail,
        "session_id": row.session_id,
        "correlation": correlation,
        "created_at": row.created_at.isoformat(),
    }
```

补齐 imports（`timedelta`、`select`、`AuditLog`）。

- [ ] **Step 4: 加 API 路由**

`backend/src/agent_platform/trace/api.py`：

```python
@router.get("/sessions/{session_id}/operations")
async def session_operations(
    session_id: str,
    request: Request,
    user_id: str = Query(...),
    agent_id: str | None = None,
) -> dict:
    try:
        return await request.app.state.trace_service.list_operations(
            user_id=user_id,
            session_id=session_id,
            agent_id=agent_id,
        )
    except KeyError:
        raise HTTPException(status_code=404, detail="会话不存在")
```

- [ ] **Step 5: 跑测试确认通过**

Run: `cd backend && PYTHONPATH=backend/src .venv/Scripts/python.exe -m pytest tests/test_trace_operations.py -q`
Expected: PASS。

- [ ] **Step 6: 提交**

```bash
git add backend/src/agent_platform/trace/service.py backend/src/agent_platform/trace/api.py backend/tests/test_trace_operations.py
git commit -m "feat(trace): add session operations query API"
```

---

### Task 2: AuditMiddleware 采集会话/文件/技能/MCP 操作

**Files:**
- Modify: `backend/src/agent_platform/api/middleware.py`
- Test: `backend/tests/test_audit_middleware.py`

**Interfaces:**
- Consumes: `write_audit`（已支持 `session_id`）。
- Produces: `AuditMiddleware` 对以下请求在 2xx 后写入审计：
  - `POST /chat` 或 `/chat/` → `chat.submit`，`session_id` 取 body，`agent_id` 入 detail；
  - `POST /sessions` 或 `/sessions/` → `session.create`，`agent_id`/`workspace_id` 入 detail（原生路由拿不到响应 id，不写 `session_id`）；
  - `DELETE /sessions/{id}` → `session.delete`，`session_id` 取路径，`agent_id` 取 query；
  - `PUT /workspace/files/text` → `file.write`，`session_id`/`agent_id` 取 query，`resource_id` 与 detail.path 取 query 的 `path`；
  - `POST /workspace/skill/upload` → `skill.upload`；`DELETE /workspace/skill/{name}` → `skill.delete`；`POST /workspace/mcp`、`POST /workspace/mcp/from-library` → `mcp.add`；`DELETE /workspace/mcp/{name}` → `mcp.remove`。以上 `session_id`/`agent_id` 取 query。

- [ ] **Step 1: 写失败测试**

`backend/tests/test_audit_middleware.py`：

```python
import asyncio

from sqlalchemy import select

from agent_platform.db.models import AuditLog

from tests.test_trace_api import _setup


async def _wait_audit(app, action):
    for _ in range(50):
        async with app.state.platform_session_factory() as session:
            row = await session.scalar(
                select(AuditLog).where(AuditLog.action == action)
            )
        if row is not None:
            return row
        await asyncio.sleep(0.02)
    return None


async def test_chat_submit_records_session(client, app):
    token, user_id, agent_id = await _setup(client, app)
    headers = {"Authorization": f"Bearer {token}"}
    resp = await client.post(
        "/chat/",
        json={"agent_id": agent_id, "session_id": "s" * 32, "input": None},
        headers=headers,
    )
    assert resp.status_code < 500
    row = await _wait_audit(app, "chat.submit")
    assert row is not None
    assert row.session_id == "s" * 32
    assert row.detail["agent_id"] == agent_id


async def test_session_delete_records_path_and_query(client, app):
    token, user_id, agent_id = await _setup(client, app)
    resp = await client.delete(
        "/sessions/" + "s" * 32,
        params={"agent_id": agent_id},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code in (200, 404)
    row = await _wait_audit(app, "session.delete")
    assert row is not None
    assert row.session_id == "s" * 32
    assert row.detail["agent_id"] == agent_id
```

> 测试夹具 `client`/`app` 来自 `tests/conftest.py`；`/chat/` 与 `/sessions/...` 是 AgentScope 原生路由，失败响应也可接受，但审计只在 2xx 写；若环境返回 4xx，请给该测试补最小数据（见 Task 4 的 `_seed_session`）或改用 2xx 路由断言。实现前先跑现有测试确认 `client` fixture 可用。

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backend && PYTHONPATH=backend/src .venv/Scripts/python.exe -m pytest tests/test_audit_middleware.py -q`
Expected: FAIL（无审计行）。

- [ ] **Step 3: 重构 `_action` 为意图提取**

在 `middleware.py` 顶部加：

```python
from dataclasses import dataclass
from urllib.parse import parse_qs


@dataclass
class _AuditIntent:
    action: str
    resource_type: str | None = None
    resource_id: str | None = None
    session_id: str | None = None
    detail: dict[str, Any] | None = None
```

新增辅助：

```python
def _query_params(scope: dict) -> dict[str, str]:
    parsed = parse_qs(
        scope.get("query_string", b"").decode("latin-1"),
        keep_blank_values=True,
    )
    return {key: values[0] for key, values in parsed.items()}
```

`AuditMiddleware.__call__` 改为：

```python
        method = scope.get("method", "GET")
        path = scope.get("path", "")
        intent, receive = await self._intent(scope, method, path, receive)
        if intent is None:
            return await self.app(scope, receive, send)
```

并新增：

```python
    async def _intent(self, scope, method, path, receive):
        if method == "POST" and path in ("/chat/", "/chat"):
            body, replay = await _buffer_json_body(receive)
            body = body if isinstance(body, dict) else {}
            return (
                _AuditIntent(
                    action="chat.submit",
                    resource_type="session",
                    session_id=str(body.get("session_id") or "") or None,
                    detail={"agent_id": body.get("agent_id")},
                ),
                replay,
            )
        if method == "POST" and path in ("/sessions/", "/sessions"):
            body, replay = await _buffer_json_body(receive)
            body = body if isinstance(body, dict) else {}
            return (
                _AuditIntent(
                    action="session.create",
                    resource_type="session",
                    detail={
                        "agent_id": body.get("agent_id"),
                        "workspace_id": body.get("workspace_id"),
                    },
                ),
                replay,
            )
        if method == "DELETE" and _match(path, "/sessions"):
            return (
                _AuditIntent(
                    action="session.delete",
                    resource_type="session",
                    session_id=path.rsplit("/", 1)[-1] or None,
                    detail={"agent_id": _query_params(scope).get("agent_id")},
                ),
                receive,
            )
        params = _query_params(scope)
        if method == "PUT" and path == "/workspace/files/text":
            target = params.get("path") or None
            return (
                _AuditIntent(
                    action="file.write",
                    resource_type="workspace_file",
                    resource_id=target,
                    session_id=params.get("session_id") or None,
                    detail={"agent_id": params.get("agent_id"), "path": target},
                ),
                receive,
            )
        if method == "POST" and path == "/workspace/skill/upload":
            return (
                _AuditIntent(
                    action="skill.upload",
                    resource_type="skill",
                    session_id=params.get("session_id") or None,
                    detail={"agent_id": params.get("agent_id")},
                ),
                receive,
            )
        if method == "DELETE" and _match(path, "/workspace/skill/"):
            return (
                _AuditIntent(
                    action="skill.delete",
                    resource_type="skill",
                    resource_id=path.rsplit("/", 1)[-1] or None,
                    session_id=params.get("session_id") or None,
                    detail={"agent_id": params.get("agent_id")},
                ),
                receive,
            )
        if method == "POST" and path in (
            "/workspace/mcp",
            "/workspace/mcp/from-library",
        ):
            return (
                _AuditIntent(
                    action="mcp.add",
                    resource_type="mcp",
                    session_id=params.get("session_id") or None,
                    detail={"agent_id": params.get("agent_id")},
                ),
                receive,
            )
        if method == "DELETE" and _match(path, "/workspace/mcp/"):
            return (
                _AuditIntent(
                    action="mcp.remove",
                    resource_type="mcp",
                    resource_id=path.rsplit("/", 1)[-1] or None,
                    session_id=params.get("session_id") or None,
                    detail={"agent_id": params.get("agent_id")},
                ),
                receive,
            )
        # 保留现有 agent/credential/model 管理端审计
        if method in WRITE_METHODS:
            for table in ("agent", "credential", "model"):
                if _match(path, f"/{table}"):
                    verb = {
                        "POST": "create",
                        "PUT": "update",
                        "PATCH": "update",
                        "DELETE": "delete",
                    }[method]
                    return (
                        _AuditIntent(
                            action=f"{table}.{verb}",
                            resource_type=table,
                        ),
                        receive,
                    )
        return None, receive
```

`send_wrapper` 写审计时传 `intent` 各字段（`session_id`、`resource_id`、`detail`）。

- [ ] **Step 4: 跑测试确认通过**

Run: `cd backend && PYTHONPATH=backend/src .venv/Scripts/python.exe -m pytest tests/test_audit_middleware.py -q`
Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add backend/src/agent_platform/api/middleware.py backend/tests/test_audit_middleware.py
git commit -m "feat(audit): record session-scoped platform operations"
```

---

### Task 3: 平台会话创建与空间操作显式审计

**Files:**
- Modify: `backend/src/agent_platform/api/user_agents.py`
- Modify: `backend/src/agent_platform/api/spaces.py`
- Test: `backend/tests/test_spaces_api.py`（追加）、`backend/tests/test_audit_middleware.py`（追加）

**Interfaces:**
- Consumes: `write_audit(app.state.platform_session_factory, ...)`。
- Produces: 额外审计动作 `session.create`（带 `session_id`）、`space.create` / `space.rename` / `space.delete`（`detail.agent_id`、`detail.name`）。

- [ ] **Step 1: 写失败测试**

在 `test_spaces_api.py` 追加：

```python
from sqlalchemy import select

from agent_platform.db.models import AuditLog


async def test_space_create_and_delete_audited(client, app):
    user, token, agent_id = await _setup_user_and_agent(client, app)  # 复用该文件现有夹具
    resp = await client.post(
        f"/api/agents/{agent_id}/spaces",
        json={"name": "审计空间"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 201, resp.text
    space_id = resp.json()["id"]
    async with app.state.platform_session_factory() as session:
        row = await session.scalar(
            select(AuditLog).where(
                AuditLog.action == "space.create",
                AuditLog.resource_id == space_id,
            )
        )
    assert row is not None
    assert row.detail["agent_id"] == agent_id
```

> 若该文件的用户/智能体夹具名称不同，沿用文件里已有的创建方式；不要新建并行夹具。

在 `test_audit_middleware.py` 追加：调用平台路由 `POST /api/agents/{agent_id}/sessions`（需先按 `test_trace_api._setup` 造分配数据），断言存在 `session.create` 且 `session_id` 非空。

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backend && PYTHONPATH=backend/src .venv/Scripts/python.exe -m pytest tests/test_spaces_api.py tests/test_audit_middleware.py -q`
Expected: FAIL。

- [ ] **Step 3: 在路由成功后写审计**

`spaces.py` 三个路由在 `commit()` 之后、返回之前：

```python
    await write_audit(
        request.app.state.platform_session_factory,
        user_id=user["id"],
        username=user["username"],
        action="space.create",  # rename/delete 同理
        resource_type="space",
        resource_id=space.id,
        detail={"agent_id": agent_id, "name": space.name},
        ip=request.client.host if request.client else None,
    )
```

审计写失败不得影响响应：

```python
    try:
        await write_audit(...)
    except Exception:
        logger.exception("failed to write space audit")
```

`user_agents.py` 的 `create_agent_session` 在拿到 `session_id` 且会话创建成功后写：

```python
    await write_audit(
        request.app.state.platform_session_factory,
        user_id=user["id"],
        username=user["username"],
        action="session.create",
        resource_type="session",
        resource_id=session_id,
        session_id=session_id,
        detail={"agent_id": agent_id},
        ip=request.client.host if request.client else None,
    )
```

- [ ] **Step 4: 跑测试确认通过并提交**

Run: `cd backend && PYTHONPATH=backend/src .venv/Scripts/python.exe -m pytest tests/test_spaces_api.py tests/test_audit_middleware.py -q`
Expected: PASS。

```bash
git add backend/src/agent_platform/api/spaces.py backend/src/agent_platform/api/user_agents.py backend/tests
git commit -m "feat(audit): record platform session and space operations"
```

---

### Task 4: 管理端「平台操作」Tab

**Files:**
- Modify: `admin-web/src/api/traces.ts`
- Create: `admin-web/src/components/trace/OperationsTimeline.tsx`
- Modify: `admin-web/src/pages/TracesPage.tsx`
- Test: `pnpm build`（TS 类型即校验）

**Interfaces:**
- Consumes: `GET /api/admin/traces/sessions/{id}/operations`。
- Produces:
  - `TraceOperation`、`TraceOperations` 类型；
  - `fetchTraceOperations(sessionId, query)`；
  - `<OperationsTimeline items={...} total={...} truncated={...} />`。

- [ ] **Step 1: 加 API 类型与函数**

`traces.ts`：

```ts
export interface TraceOperation {
  id: string;
  action: string;
  resource_type: string | null;
  resource_id: string | null;
  detail: Record<string, unknown> | null;
  session_id: string | null;
  correlation: 'session' | 'time_window';
  created_at: string;
}

export interface TraceOperations {
  items: TraceOperation[];
  total: number;
  truncated: boolean;
}

export function fetchTraceOperations(
  sessionId: string,
  params: { user_id: string; agent_id?: string },
): Promise<TraceOperations> {
  return apiClient.get(`/admin/traces/sessions/${sessionId}/operations`, params);
}
```

> 按现有 `fetchTraceMessages` 的 client 用法照抄 URL 前缀与参数序列化方式。

- [ ] **Step 2: 新建时间线组件**

`OperationsTimeline.tsx` 使用 `Timeline`：精确关联 `color="blue"`；时间窗口关联 `color="gray"` 并加 `Tag`「时间窗口」。每项显示 action、resource_id、时间、`detail` 折叠 JSON。空列表显示 `Empty`；`truncated` 时显示「仅展示前 500 条，共 N 条」。

- [ ] **Step 3: 接入 TracesPage**

- 新增 state：`operations`、`loadingOperations`、`operationsRequest` 引用（与 detail 请求同样的防陈旧逻辑）。
- Tab 的 `onChange` 在切到 `operations` 时调用 `loadOperations()`；
- `openSession` 时清空 operations；`selectedRef` 变化时丢弃旧响应；
- Tab item：`{ key: 'operations', label: '平台操作', children: <OperationsTimeline ... /> }`。

- [ ] **Step 4: 构建**

Run: `cd admin-web && pnpm build`
Expected: PASS（无 TS 错误）。

- [ ] **Step 5: 提交**

```bash
git add admin-web/src
git commit -m "feat(admin): show platform operations timeline"
```

---

### Task 5: 文档与全量验证

**Files:**
- Modify: `docs/superpowers/specs/2026-12-08-admin-conversation-tracing-design.md`（§9.1 动作表与 §17 偏差说明）
- Test: 全量后端 + 管理端构建

- [ ] **Step 1: 修正文档偏差**

- §9.1 动作表：把 `file.upload` / `file.delete` 改为实际存在的 `file.write`（`PUT /workspace/files/text`）、`skill.upload`、`skill.delete`、`mcp.add`、`mcp.remove`；注明 AgentScope 2.0.12 没有通用文件上传/删除路由。
- §9.1 的 `session.create` 说明：原生 `/sessions/` 路由无响应 id，只记 `agent_id`；平台路由 `/api/agents/{id}/sessions` 记 `session_id`。
- §10.4 已实现，无需改响应结构；补充「时间窗口包含该用户会话期间的非会话操作（如登录）」。

- [ ] **Step 2: 全量验证**

```bash
cd backend && PYTHONPATH=backend/src .venv/Scripts/python.exe -m pytest -q
cd admin-web && pnpm build
```

Expected: 全部通过。

- [ ] **Step 3: 提交**

```bash
git add docs
git commit -m "docs(trace): align phase 2 operations with actual routes"
```

---

## Self-Review

- 覆盖 F8 平台操作时间线：Task 1-4。
- 审计动作与真实路由核对：无通用文件上传路由，故用 `file.write`/`skill.*`/`mcp.*`。
- 关联规则与 500 条截断：Task 1。
- 管理端不新增依赖：Task 4。
- 时间窗口可能包含登录等噪声：与 spec 一致，文档已说明。
