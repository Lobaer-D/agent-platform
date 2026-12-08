# 对话追踪 Phase 3（Langfuse 集成）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在环境变量开关 `LANGFUSE_ENABLED`（默认 false）控制下，把 AgentScope 的 LLM/工具调用链路通过 OpenTelemetry 导出到自托管 Langfuse；管理端在会话详情中提供「在 Langfuse 查看链路」入口。关闭开关时后端行为与现在完全一致。

**Architecture:** 新增 `trace/langfuse.py`：启用且配置了 key 时创建 `TracerProvider` + `BatchSpanProcessor` + OTLP/HTTP exporter（Basic Auth），并在 AgentScope 的 `extra_agent_middlewares` 中按请求追加 `PlatformTracingMiddleware`（父 span，写入用户/会话/智能体维度）与 AgentScope 自带 `TracingMiddleware`（子 span）。新增 `GET /api/admin/traces/langfuse-link` 渲染跳转 URL；管理端详情区显示按钮。Langfuse 自托管栈放入 compose 的 `langfuse` profile，复用平台 Postgres（独立数据库）与 Redis（db 1）。

**Tech Stack:** Python 3.11+, OpenTelemetry SDK/OTLP HTTP exporter, AgentScope 2.0.12 `TracingMiddleware`, FastAPI, React + Ant Design, Docker Compose。

## Global Constraints

- `LANGFUSE_ENABLED` 默认 `false`；关闭时不创建 provider、不挂中间件、不导出、不新增任何启动开销。所有 Langfuse 配置只从环境变量读取。
- Langfuse 不可达不得影响聊天：导出失败由 `BatchSpanProcessor` 丢弃并记日志；setup 本身失败只记日志并继续启动。
- 不记录用户消息正文/工具输出正文到 `PlatformTracingMiddleware` 的属性（只放 id 维度）；正文由 AgentScope `TracingMiddleware` 的既有语义处理。
- 新增依赖需写入 `backend/pyproject.toml` 并更新 `backend/uv.lock`；不得引入前端依赖。
- 平台时间戳 naive UTC 不变；compose 默认 `TZ=UTC` 保持不变。
- 每个任务结束提交；提交信息以 `Co-Authored-By: Claude Code <noreply@anthropic.com>` 结尾。

---

### Task 1: 配置项、链接渲染与 OTel 初始化

**Files:**
- Modify: `backend/src/agent_platform/app/config.py`
- Create: `backend/src/agent_platform/trace/langfuse.py`
- Test: `backend/tests/test_langfuse.py`
- Modify: `backend/pyproject.toml`（新增 `opentelemetry-sdk`、`opentelemetry-exporter-otlp-proto-http`）

**Interfaces:**
- Consumes: `Settings`。
- Produces:
  - Settings 字段：`langfuse_enabled: bool = False`、`langfuse_host: str = "http://langfuse-web:3000"`、`langfuse_public_url: str = ""`、`langfuse_public_key: str = ""`、`langfuse_secret_key: str = ""`、`langfuse_project_id: str = ""`、`langfuse_trace_url_template: str = ""`、`langfuse_environment: str = "production"`。
  - `def build_trace_url(settings: Settings, session_id: str) -> str | None`
  - `class LangfuseRuntime`（含 `shutdown()`）
  - `def setup_langfuse(settings: Settings) -> LangfuseRuntime | None`
  - `class PlatformTracingMiddleware(MiddlewareBase)`

- [ ] **Step 1: 写失败测试**

`backend/tests/test_langfuse.py`：

```python
from agent_platform.app.config import Settings
from agent_platform.trace.langfuse import build_trace_url, setup_langfuse


def _settings(**kwargs):
    base = dict(
        langfuse_enabled=True,
        langfuse_public_url="http://localhost:3000",
        langfuse_project_id="demo",
    )
    base.update(kwargs)
    return Settings(**base)


def test_build_trace_url_uses_default_template():
    url = build_trace_url(_settings(), "abc123")
    assert url == "http://localhost:3000/project/demo/traces?sessionId=abc123"


def test_build_trace_url_custom_template():
    settings = _settings(
        langfuse_trace_url_template="{base}/p/{project_id}/t?sessionId={session_id}"
    )
    assert build_trace_url(settings, "abc123") == (
        "http://localhost:3000/p/demo/t?sessionId=abc123"
    )


def test_build_trace_url_disabled_returns_none():
    assert build_trace_url(_settings(langfuse_enabled=False), "abc") is None


def test_setup_langfuse_disabled_returns_none():
    assert setup_langfuse(_settings(langfuse_enabled=False)) is None


def test_setup_langfuse_without_keys_returns_none():
    assert setup_langfuse(_settings()) is None
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backend && PYTHONPATH=backend/src .venv/Scripts/python.exe -m pytest tests/test_langfuse.py -q`
Expected: FAIL（模块不存在）。

- [ ] **Step 3: 实现链接渲染与 setup**

`config.py` 加字段（布尔/字符串，默认如上）。`trace/langfuse.py`：

```python
"""Optional Langfuse export via OpenTelemetry."""

from __future__ import annotations

import base64
import logging
from dataclasses import dataclass

from agentscope.middleware import MiddlewareBase, TracingMiddleware
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
    OTLPSpanExporter,
)
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from ..app.config import Settings

logger = logging.getLogger(__name__)

_DEFAULT_TEMPLATE = "{base}/project/{project_id}/traces?sessionId={session_id}"


def build_trace_url(settings: Settings, session_id: str) -> str | None:
    if not settings.langfuse_enabled:
        return None
    base = settings.langfuse_public_url.rstrip("/")
    if not base:
        return None
    template = settings.langfuse_trace_url_template or _DEFAULT_TEMPLATE
    if "{session_id}" not in template:
        logger.warning(
            "LANGFUSE_TRACE_URL_TEMPLATE lacks {session_id}; ignoring it"
        )
        template = _DEFAULT_TEMPLATE
    if "{project_id}" in template and not settings.langfuse_project_id:
        return base
    try:
        return template.format(
            base=base,
            project_id=settings.langfuse_project_id,
            session_id=session_id,
        )
    except (KeyError, ValueError):
        logger.warning("invalid LANGFUSE_TRACE_URL_TEMPLATE", exc_info=True)
        return base


@dataclass
class LangfuseRuntime:
    provider: TracerProvider

    def shutdown(self) -> None:
        self.provider.shutdown()


def setup_langfuse(settings: Settings) -> LangfuseRuntime | None:
    if not settings.langfuse_enabled:
        return None
    if not settings.langfuse_public_key or not settings.langfuse_secret_key:
        logger.warning("LANGFUSE_ENABLED but keys are missing; disabled")
        return None
    try:
        resource = Resource.create({
            "service.name": "agent-platform",
            "deployment.environment": settings.langfuse_environment,
        })
        provider = TracerProvider(resource=resource)
        token = base64.b64encode(
            f"{settings.langfuse_public_key}:{settings.langfuse_secret_key}".encode()
        ).decode("ascii")
        exporter = OTLPSpanExporter(
            endpoint=f"{settings.langfuse_host.rstrip('/')}/api/public/otel/v1/traces",
            headers={"Authorization": f"Basic {token}"},
        )
        provider.add_span_processor(BatchSpanProcessor(exporter))
        trace.set_tracer_provider(provider)
        return LangfuseRuntime(provider=provider)
    except Exception:
        logger.exception("failed to initialize Langfuse tracing")
        return None


class PlatformTracingMiddleware(MiddlewareBase):
    """Parent span carrying Langfuse user/session/agent dimensions."""

    def __init__(self, user_id: str, agent_id: str, session_id: str) -> None:
        self._user_id = user_id
        self._agent_id = agent_id
        self._session_id = session_id

    async def on_reply(self, agent, input_kwargs, next_handler):
        tracer = trace.get_tracer("agent-platform")
        with tracer.start_as_current_span("agent.reply") as span:
            span.set_attribute("langfuse.user.id", self._user_id)
            span.set_attribute("langfuse.session.id", self._session_id)
            span.set_attribute("langfuse.trace.name", f"session:{self._session_id}")
            span.set_attribute(
                "langfuse.trace.metadata.agent_id", self._agent_id
            )
            async for item in next_handler(**input_kwargs):
                yield item


def agent_tracing_middlewares(
    user_id: str,
    agent_id: str,
    session_id: str,
) -> list:
    return [
        PlatformTracingMiddleware(user_id, agent_id, session_id),
        TracingMiddleware(),
    ]
```

> 若 `TracingMiddleware()` 构造参数与当前 AgentScope 版本不符，改用其签名要求的参数（读 `agentscope/middleware/_tracing/_trace.py` 确认），不要跳过该中间件。

- [ ] **Step 4: 依赖与锁文件**

在 `backend/pyproject.toml` dependencies 末尾加：

```toml
  "opentelemetry-sdk>=1.27",
  "opentelemetry-exporter-otlp-proto-http>=1.27",
```

Run: `cd backend && uv lock`
Expected: `uv.lock` 更新且 `uv sync --frozen --no-install-project`（如实现者需要验证）不报缺包。

- [ ] **Step 5: 跑测试确认通过**

Run: `cd backend && PYTHONPATH=backend/src .venv/Scripts/python.exe -m pytest tests/test_langfuse.py -q`
Expected: PASS（启用路径测试未覆盖 provider 全局副作用时不要新增会设置全局 provider 的断言）。

- [ ] **Step 6: 提交**

```bash
git add backend/pyproject.toml backend/uv.lock backend/src/agent_platform/app/config.py backend/src/agent_platform/trace/langfuse.py backend/tests/test_langfuse.py
git commit -m "feat(trace): add optional Langfuse OTel setup"
```

---

### Task 2: 运行时装配与开关

**Files:**
- Modify: `backend/src/agent_platform/app/runtime.py`
- Test: `backend/tests/test_langfuse.py`（追加）、`backend/tests/test_trace_api.py`（不回归）

**Interfaces:**
- Consumes: `setup_langfuse`、`agent_tracing_middlewares`。
- Produces: `app.state.langfuse_runtime`（关闭时为 `None`）；关闭时 `_agent_middlewares` 返回值与现在完全一致；启用时返回 `[SandboxKeepaliveMiddleware?...] + [PlatformTracingMiddleware, TracingMiddleware]`。

- [ ] **Step 1: 写失败测试**

```python
from agent_platform.app.runtime import build_app


async def test_disabled_langfuse_leaves_runtime_none(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    app = build_app()
    assert app.state.langfuse_runtime is None
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backend && PYTHONPATH=backend/src .venv/Scripts/python.exe -m pytest tests/test_langfuse.py -q`
Expected: FAIL（无 `langfuse_runtime`）。

- [ ] **Step 3: 装配**

- `build_app` 顶部：`langfuse_runtime = setup_langfuse(settings)`。
- `_agent_middlewares`：先构造现有 sandbox 列表，若 `langfuse_runtime is not None` 则 `middlewares.extend(agent_tracing_middlewares(user_id, agent_id, session_id))`；顺序为 sandbox 在前、`PlatformTracingMiddleware` 在 `TracingMiddleware` 前。
- `app.state.langfuse_runtime = langfuse_runtime`。
- lifespan 退出时调用 `shutdown()`（在现有 lifespan 的 finally 中，异常安全）。
- 新增 `app.state.langfuse_link = (lambda session_id: build_trace_url(settings, session_id))` 或直接让 API 读 settings。

- [ ] **Step 4: 跑测试 + 提交**

Run: `cd backend && PYTHONPATH=backend/src .venv/Scripts/python.exe -m pytest tests/test_langfuse.py tests/test_trace_api.py -q`
Expected: PASS。

```bash
git add backend/src/agent_platform/app/runtime.py backend/tests/test_langfuse.py
git commit -m "feat(trace): wire Langfuse runtime behind env switch"
```

---

### Task 3: 管理端 Langfuse 链接接口与 UI

**Files:**
- Modify: `backend/src/agent_platform/trace/api.py`
- Modify: `admin-web/src/api/traces.ts`
- Modify: `admin-web/src/pages/TracesPage.tsx`
- Test: `backend/tests/test_trace_api.py`（追加）、`pnpm build`

**Interfaces:**
- Produces:
  - `GET /api/admin/traces/langfuse-link?session_id=...` → `{"enabled": bool, "url": str | null}`。
  - `fetchLangfuseLink(sessionId)`；
  - 概览 Tab 中 `enabled` 时显示「在 Langfuse 查看链路」按钮（`window.open(url, '_blank', 'noopener')`）。

- [ ] **Step 1: 写失败测试**

在 `test_trace_api.py` 追加：

```python
async def test_langfuse_link_disabled_by_default(client, app):
    token = await login(client)
    resp = await client.get(
        "/api/admin/traces/langfuse-link",
        headers=auth(token),
        params={"session_id": "s" * 32},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"enabled": False, "url": None}
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd backend && PYTHONPATH=backend/src .venv/Scripts/python.exe -m pytest tests/test_trace_api.py -q`
Expected: FAIL（404）。

- [ ] **Step 3: 实现接口**

```python
@router.get("/langfuse-link")
async def langfuse_link(
    request: Request,
    session_id: str = Query(...),
) -> dict:
    url = build_trace_url(request.app.state.settings, session_id)
    return {"enabled": url is not None, "url": url}
```

- [ ] **Step 4: 前端**

`traces.ts` 加：

```ts
export interface TraceLangfuseLink {
  enabled: boolean;
  url: string | null;
}

export function fetchLangfuseLink(sessionId: string): Promise<TraceLangfuseLink> {
  return apiClient.get('/admin/traces/langfuse-link', { session_id: sessionId });
}
```

`TracesPage`：`openSession` 成功后并行加载链接；概览 Tab 的 `Descriptions` 下方：

```tsx
{langfuseLink?.enabled && langfuseLink.url && (
  <Button
    style={{ marginTop: 16 }}
    onClick={() => window.open(langfuseLink.url!, '_blank', 'noopener')}
  >
    在 Langfuse 查看链路
  </Button>
)}
```

- [ ] **Step 5: 测试与构建**

Run: `cd backend && PYTHONPATH=backend/src .venv/Scripts/python.exe -m pytest tests/test_trace_api.py -q`
Run: `cd admin-web && pnpm build`
Expected: PASS。

- [ ] **Step 6: 提交**

```bash
git add backend/src/agent_platform/trace/api.py backend/tests/test_trace_api.py admin-web/src
git commit -m "feat(admin): link to Langfuse trace from session overview"
```

---

### Task 4: Langfuse 自托管 compose profile 与环境模板

**Files:**
- Modify: `docker-compose.yml`
- Modify: `.env.example`
- Modify: `backend/.env.example`
- Modify: `README.md`

**Interfaces:**
- Consumes: 平台 `postgres` / `redis` 服务。
- Produces: `docker compose --profile langfuse up -d` 拉起 `langfuse-db-init`、`langfuse-clickhouse`、`langfuse-minio`、`langfuse-worker`、`langfuse-web`；无 profile 时 `docker compose up -d` 行为不变。

- [ ] **Step 1: compose 服务**

按以下结构追加（与 `.tmp/repos/WeKnora/docker-compose.yml` 的 Langfuse 段一致，只改服务名/库名/密码来源）：

```yaml
  langfuse-db-init:
    profiles: ["langfuse"]
    image: postgres:16
    depends_on:
      postgres:
        condition: service_healthy
    environment:
      PGPASSWORD: ${POSTGRES_PASSWORD:-platform}
    entrypoint: ["sh", "-c"]
    command:
      - |
        set -e
        if psql -h postgres -U ${POSTGRES_USER:-platform} -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='${LANGFUSE_DB_NAME:-langfuse}'" | grep -q 1; then
          echo "langfuse database exists"
        else
          psql -h postgres -U ${POSTGRES_USER:-platform} -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE \"${LANGFUSE_DB_NAME:-langfuse}\" TEMPLATE template0;"
        fi
    restart: "no"

  langfuse-clickhouse:
    profiles: ["langfuse"]
    image: clickhouse/clickhouse-server:24.8
    user: "101:101"
    environment:
      CLICKHOUSE_DB: default
      CLICKHOUSE_USER: ${LANGFUSE_CLICKHOUSE_USER:-clickhouse}
      CLICKHOUSE_PASSWORD: ${LANGFUSE_CLICKHOUSE_PASSWORD:-clickhouse}
    volumes:
      - langfuse_clickhouse_data:/var/lib/clickhouse
      - langfuse_clickhouse_logs:/var/log/clickhouse-server
    healthcheck:
      test: wget --no-verbose --tries=1 --spider http://localhost:8123/ping || exit 1
      interval: 5s
      timeout: 5s
      retries: 10
      start_period: 10s
    restart: unless-stopped

  langfuse-minio:
    profiles: ["langfuse"]
    image: minio/minio:latest
    entrypoint: sh
    command: -c 'mkdir -p /data/langfuse && minio server --address ":9000" --console-address ":9001" /data'
    environment:
      MINIO_ROOT_USER: ${LANGFUSE_MINIO_USER:-langfuseminio}
      MINIO_ROOT_PASSWORD: ${LANGFUSE_MINIO_PASSWORD:-langfuseminiosecret}
    ports:
      - "${LANGFUSE_MINIO_S3_PORT:-9100}:9000"
      - "${LANGFUSE_MINIO_CONSOLE_PORT:-9101}:9001"
    volumes:
      - langfuse_minio_data:/data
    healthcheck:
      test: ["CMD", "mc", "ready", "local"]
      interval: 5s
      timeout: 10s
      retries: 5
    restart: unless-stopped

  langfuse-worker:
    profiles: ["langfuse"]
    image: langfuse/langfuse-worker:3
    depends_on:
      langfuse-db-init:
        condition: service_completed_successfully
      redis:
        condition: service_started
      langfuse-clickhouse:
        condition: service_healthy
      langfuse-minio:
        condition: service_healthy
    environment: &langfuse-env
      DATABASE_URL: postgresql://${POSTGRES_USER:-platform}:${POSTGRES_PASSWORD:-platform}@postgres:5432/${LANGFUSE_DB_NAME:-langfuse}
      REDIS_CONNECTION_STRING: redis://redis:6379/1
      SALT: ${LANGFUSE_SALT:-change-me-langfuse-salt}
      ENCRYPTION_KEY: ${LANGFUSE_ENCRYPTION_KEY:-0000000000000000000000000000000000000000000000000000000000000000}
      NEXTAUTH_URL: ${LANGFUSE_NEXTAUTH_URL:-http://localhost:3000}
      NEXTAUTH_SECRET: ${LANGFUSE_NEXTAUTH_SECRET:-change-me-langfuse-nextauth}
      TELEMETRY_ENABLED: "false"
      CLICKHOUSE_URL: http://langfuse-clickhouse:8123
      CLICKHOUSE_MIGRATION_URL: clickhouse://langfuse-clickhouse:9000
      CLICKHOUSE_USER: ${LANGFUSE_CLICKHOUSE_USER:-clickhouse}
      CLICKHOUSE_PASSWORD: ${LANGFUSE_CLICKHOUSE_PASSWORD:-clickhouse}
      CLICKHOUSE_CLUSTER_ENABLED: "false"
      LANGFUSE_S3_EVENT_UPLOAD_BUCKET: langfuse
      LANGFUSE_S3_EVENT_UPLOAD_REGION: auto
      LANGFUSE_S3_EVENT_UPLOAD_ACCESS_KEY_ID: ${LANGFUSE_MINIO_USER:-langfuseminio}
      LANGFUSE_S3_EVENT_UPLOAD_SECRET_ACCESS_KEY: ${LANGFUSE_MINIO_PASSWORD:-langfuseminiosecret}
      LANGFUSE_S3_EVENT_UPLOAD_ENDPOINT: http://langfuse-minio:9000
      LANGFUSE_S3_EVENT_UPLOAD_FORCE_PATH_STYLE: "true"
      LANGFUSE_S3_EVENT_UPLOAD_PREFIX: events/
      LANGFUSE_S3_MEDIA_UPLOAD_BUCKET: langfuse
      LANGFUSE_S3_MEDIA_UPLOAD_REGION: auto
      LANGFUSE_S3_MEDIA_UPLOAD_ACCESS_KEY_ID: ${LANGFUSE_MINIO_USER:-langfuseminio}
      LANGFUSE_S3_MEDIA_UPLOAD_SECRET_ACCESS_KEY: ${LANGFUSE_MINIO_PASSWORD:-langfuseminiosecret}
      LANGFUSE_S3_MEDIA_UPLOAD_ENDPOINT: ${LANGFUSE_S3_MEDIA_UPLOAD_ENDPOINT:-http://localhost:9100}
      LANGFUSE_S3_MEDIA_UPLOAD_FORCE_PATH_STYLE: "true"
      LANGFUSE_S3_MEDIA_UPLOAD_PREFIX: media/
    restart: unless-stopped

  langfuse-web:
    profiles: ["langfuse"]
    image: langfuse/langfuse:3
    depends_on:
      langfuse-db-init:
        condition: service_completed_successfully
      redis:
        condition: service_started
      langfuse-clickhouse:
        condition: service_healthy
      langfuse-minio:
        condition: service_healthy
    ports:
      - "${LANGFUSE_WEB_PORT:-3000}:3000"
    environment:
      <<: *langfuse-env
      LANGFUSE_INIT_PROJECT_ID: ${LANGFUSE_INIT_PROJECT_ID:-}
      LANGFUSE_INIT_PROJECT_PUBLIC_KEY: ${LANGFUSE_INIT_PROJECT_PUBLIC_KEY:-}
      LANGFUSE_INIT_PROJECT_SECRET_KEY: ${LANGFUSE_INIT_PROJECT_SECRET_KEY:-}
    restart: unless-stopped
```

> 实现时优先对照官方 `docker-compose.yml`（Image `langfuse/langfuse:3` 文档）确认 `depends_on` 与 S3/ClickHouse 变量名；如官方要求额外变量（例如 `LANGFUSE_S3_EVENT_UPLOAD_BUCKET` 之外的新命名），以官方为准，不改平台其他服务。若 `minio:latest` 在目标环境不可用，改用 `pgsty/minio:RELEASE.2026-08-04T00-00-00Z`（WeKnora 已验证）。

- [ ] **Step 2: backend 服务环境变量**

在 `backend.environment` 追加：

```yaml
      LANGFUSE_ENABLED: ${LANGFUSE_ENABLED:-false}
      LANGFUSE_HOST: ${LANGFUSE_HOST:-http://langfuse-web:3000}
      LANGFUSE_PUBLIC_URL: ${LANGFUSE_PUBLIC_URL:-http://localhost:3000}
      LANGFUSE_PUBLIC_KEY: ${LANGFUSE_PUBLIC_KEY:-}
      LANGFUSE_SECRET_KEY: ${LANGFUSE_SECRET_KEY:-}
      LANGFUSE_PROJECT_ID: ${LANGFUSE_PROJECT_ID:-}
      LANGFUSE_TRACE_URL_TEMPLATE: ${LANGFUSE_TRACE_URL_TEMPLATE:-}
      LANGFUSE_ENVIRONMENT: ${LANGFUSE_ENVIRONMENT:-production}
```

注意：`LANGFUSE_ENABLED` 与后端读取的开关同名；不要与 SDK 自己的 `LANGFUSE_*` SDK 变量（`LANGFUSE_PUBLIC_KEY` 等）混淆——SDK 由我们手工构造 exporter，不依赖 SDK 自动读取。

- [ ] **Step 3: volumes 与 env 模板**

`volumes:` 追加 `langfuse_clickhouse_data`、`langfuse_clickhouse_logs`、`langfuse_minio_data`。

`.env.example` / `backend/.env.example` 追加（默认关闭）：

```dotenv
# ------------------------------------------------------------
# Langfuse 链路追踪（可选，默认关闭）
# ------------------------------------------------------------
# true 时才创建 OTel provider 并导出；关闭时无额外开销。
LANGFUSE_ENABLED=false
# 后端到 Langfuse 的容器内地址。
LANGFUSE_HOST=http://langfuse-web:3000
# 管理端跳转用的浏览器地址与项目 ID。
LANGFUSE_PUBLIC_URL=http://localhost:3000
LANGFUSE_PROJECT_ID=
# 在 Langfuse UI → Settings → API Keys 生成。
LANGFUSE_PUBLIC_KEY=
LANGFUSE_SECRET_KEY=
# 可选自定义跳转模板，必须包含 {session_id}，可用 {base}、{project_id}。
LANGFUSE_TRACE_URL_TEMPLATE=
LANGFUSE_ENVIRONMENT=production
# 自托管 profile 的本地端口/凭据（生产环境务必重新生成）。
LANGFUSE_WEB_PORT=3000
LANGFUSE_DB_NAME=langfuse
LANGFUSE_CLICKHOUSE_USER=clickhouse
LANGFUSE_CLICKHOUSE_PASSWORD=clickhouse
LANGFUSE_MINIO_USER=langfuseminio
LANGFUSE_MINIO_PASSWORD=langfuseminiosecret
LANGFUSE_SALT=change-me-langfuse-salt
LANGFUSE_ENCRYPTION_KEY=0000000000000000000000000000000000000000000000000000000000000000
LANGFUSE_NEXTAUTH_URL=http://localhost:3000
LANGFUSE_NEXTAUTH_SECRET=change-me-langfuse-nextauth
```

README 环境变量表追加 `LANGFUSE_ENABLED` 与 `LANGFUSE_PUBLIC_URL` 两行，并加一句启动命令：

```bash
LANGFUSE_ENABLED=true docker compose --profile langfuse up -d
```

- [ ] **Step 4: 校验与提交**

Run: `docker compose config -q`（若本机无 Docker，记录并跳过该步，不得声称已验证）
Expected: 无输出/成功。

```bash
git add docker-compose.yml .env.example backend/.env.example README.md
git commit -m "feat(langfuse): add opt-in self-hosted langfuse profile"
```

---

### Task 5: 文档与全量验证

**Files:**
- Modify: `docs/superpowers/specs/2026-12-08-admin-conversation-tracing-design.md`（§12 落地说明、§17 限制）
- Test: 全量后端 + 管理端构建 + 可选 compose 校验

- [ ] **Step 1: 文档**

- §12.2：记录实际属性名与中间件顺序；注明 `PlatformTracingMiddleware` 只放 id 维度，不放消息正文。
- §12.3：记录复用的数据库名 `langfuse`、Redis db 1、MinIO 端口 9100/9101，以及生产必须替换 SALT/ENCRYPTION_KEY/NEXTAUTH_SECRET。
- §17：补充「Langfuse 链路仅覆盖新产生的调用；历史会话不补导」「Langfuse SDK 版本升级可能要求调整 compose 变量」。

- [ ] **Step 2: 全量验证**

```bash
cd backend && PYTHONPATH=backend/src .venv/Scripts/python.exe -m pytest -q
cd admin-web && pnpm build
```

Expected: 全部通过。

- [ ] **Step 3: 提交**

```bash
git add docs
git commit -m "docs(trace): document phase 3 langfuse deployment"
```

---

## Self-Review

- 覆盖 F10/F11：Task 1-4；开关关闭时零行为变化：Task 1-2 测试与 early return。
- 管理端只在启用时展示入口：Task 3。
- 失败降级：setup 捕获异常 + BatchSpanProcessor 语义；聊天路径不 await 导出。
- 不新增前端依赖；后端依赖显式声明并锁文件。
- 自托管栈复用平台 Postgres/Redis，默认不启动。
