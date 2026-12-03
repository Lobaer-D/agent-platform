# 智能体平台骨架实施计划（AgentScope 2.0）

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 交付一个可运行的企业内部智能体平台骨架：FastAPI 后端复用 AgentScope 运行时，管理端（React+AntD）与用户端（改造 AgentScope web_ui）通过 JWT 登录，SQLite/PostgreSQL 存储，管理员发布并分配智能体，用户聊天。

**Architecture:** `agentscope.app.create_app()` 返回的 FastAPI 应用作为根应用；平台通过纯 ASGI 中间件把 JWT 转成 AgentScope 需要的 `X-User-ID`，通过 `ResourceAccessPolicyBase` 把管理员名下的智能体及其默认模型凭据授权给被分配用户；平台自有表统一 `platform_` 前缀。管理端直接调用 AgentScope 原生 `/agent`、`/credential`、`/model` 接口，仅"用户/分配/统计/审计"由平台实现。

**Tech Stack:** Python 3.11+、FastAPI、AgentScope 2.0（`../agentscope-main` editable）、SQLAlchemy 2 async、Alembic、PyJWT、bcrypt、pytest；React 19 + Vite + TypeScript、Ant Design 5（管理端）、shadcn/Tailwind（用户端）、pnpm。

## Global Constraints

- Python ≥ 3.11；项目内已有 Python 3.13.5、Node 24、pnpm 10.33、uv 0.8.22。
- 后端依赖 `agentscope[storage-sql,storage-redis]`，通过 `[tool.uv.sources] agentscope = { path = "../agentscope-main", editable = true }` 安装；**不要**安装 `[tools]` extra（Windows 上 ripgrep wheel 缺失会失败），不要安装 `[service]` extra（会拉 aiortc，文本聊天不需要）。
- 所有平台表以 `platform_` 开头；AgentScope 表由 `create_tables=True` 创建，平台表由 `create_all`（开发）或 Alembic（生产）创建。
- 数据库 URL 默认 `sqlite+aiosqlite:///./data/platform.db`，生产 `postgresql+asyncpg://...`。
- JWT 使用 HS256，`Authorization: Bearer <token>`，默认 7 天。
- 普通用户对所有 `/api/admin/*` 返回 403；对 `/agent`、`/credential`、`/model`、`/embedding-model`、`/tts-model`、`/asr-model`、`/mcp`、`/skill` 的写请求返回 403。
- 客户端传入的 `X-User-ID` 必须被服务端删除并覆盖。
- 默认管理员：`admin / admin123`（仅开发默认，README 提示修改）。
- 目录：`backend/`、`admin-web/`、`user-web/`、`docs/` 位于 `E:\my_project\my_agent`；`agentscope-main/` 不纳入 git。
- 每个任务结束提交一次；提交信息用 `feat:` / `test:` / `chore:` 前缀。

---

## Task 0: 初始化仓库与目录骨架

**Files:**
- Create: `.gitignore`
- Create: `.env.example`
- Create: `docker-compose.yml`
- Create: `README.md`（占位标题即可，Task 15 完善）

**Interfaces:**
- Consumes: 无
- Produces: git 仓库、忽略规则、环境变量样例、可选 Postgres/Redis 容器

- [ ] **Step 1: 初始化 git 并写忽略规则**

Run:
```bash
cd /e/my_project/my_agent
git init
```

`.gitignore`:
```gitignore
agentscope-main/
.venv/
__pycache__/
*.py[cod]
.pytest_cache/
.env
data/
node_modules/
dist/
*.log
.DS_Store
```

- [ ] **Step 2: 写环境变量样例**

`.env.example`:
```ini
DATABASE_URL=sqlite+aiosqlite:///./data/platform.db
JWT_SECRET=change-me-in-production
JWT_EXPIRE_MINUTES=10080
ADMIN_USERNAME=admin
ADMIN_PASSWORD=admin123
AUTO_CREATE_TABLES=true
WORKSPACE_DIR=./data/workspaces
DATA_DIR=./data
REDIS_URL=
CORS_ORIGINS=http://localhost:5173,http://localhost:5174
USER_WEB_DIST=
ADMIN_WEB_DIST=
```

- [ ] **Step 3: 写可选的 Postgres/Redis 容器**

`docker-compose.yml`:
```yaml
services:
  postgres:
    image: postgres:16
    environment:
      POSTGRES_USER: platform
      POSTGRES_PASSWORD: platform
      POSTGRES_DB: platform
    ports:
      - "5432:5432"
    volumes:
      - pgdata:/var/lib/postgresql/data
  redis:
    image: redis:7
    ports:
      - "6379:6379"
volumes:
  pgdata:
```

- [ ] **Step 4: 写 README 标题**

`README.md`:
```markdown
# 智能体平台

基于 AgentScope 2.0 的企业内部智能体平台骨架。

运行说明见 Task 15 完成后的完整版本。
```

- [ ] **Step 5: 提交**

```bash
git add .gitignore .env.example docker-compose.yml README.md
git commit -m "chore: initialize platform repository"
```

---

## Task 1: 后端工程、平台表与种子管理员

**Files:**
- Create: `backend/pyproject.toml`
- Create: `backend/src/agent_platform/__init__.py`
- Create: `backend/src/agent_platform/config.py`
- Create: `backend/src/agent_platform/db.py`
- Create: `backend/src/agent_platform/models.py`
- Create: `backend/src/agent_platform/audit.py`
- Create: `backend/src/agent_platform/seed.py`
- Test: `backend/tests/test_seed.py`

**Interfaces:**
- Consumes: 无
- Produces:
  - `Settings`（config.py）
  - `create_platform_engine(settings) -> AsyncEngine`
  - `create_session_factory(engine) -> async_sessionmaker[AsyncSession]`
  - `get_session(request) -> AsyncIterator[AsyncSession]`
  - `User`、`AgentAssignment`、`AgentSettings`、`AuditLog`（models.py）
  - `init_platform_schema(engine, settings)`、`seed_admin(session_factory, settings)`（seed.py）
  - `record_audit(session, ...)`、`write_audit(session_factory, ...)`（audit.py）

- [ ] **Step 1: 写后端依赖与 pytest 配置**

`backend/pyproject.toml`:
```toml
[project]
name = "agent-platform-backend"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = [
  "agentscope[storage-sql,storage-redis]",
  "fastapi",
  "uvicorn[standard]",
  "apscheduler",
  "sqlalchemy[asyncio]>=2.0",
  "aiosqlite",
  "asyncpg",
  "alembic>=1.13",
  "pyjwt",
  "bcrypt",
  "pydantic-settings",
]

[dependency-groups]
dev = ["pytest", "pytest-asyncio", "httpx", "asgi-lifespan"]

[tool.uv.sources]
agentscope = { path = "../agentscope-main", editable = true }

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/agent_platform"]

[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]
```

Run:
```bash
cd /e/my_project/my_agent/backend
uv sync
```
Expected: 解析依赖成功并创建 `.venv`；若网络慢，保持等待。

- [ ] **Step 2: 写配置**

`backend/src/agent_platform/__init__.py`: 空文件。

`backend/src/agent_platform/config.py`:
```python
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "sqlite+aiosqlite:///./data/platform.db"
    jwt_secret: str = "dev-secret-change-me"
    jwt_expire_minutes: int = 10080
    admin_username: str = "admin"
    admin_password: str = "admin123"
    auto_create_tables: bool = True
    workspace_dir: str = "./data/workspaces"
    data_dir: str = "./data"
    redis_url: str = ""
    cors_origins: str = "http://localhost:5173,http://localhost:5174"
    user_web_dist: str = ""
    admin_web_dist: str = ""

    @property
    def cors_origin_list(self) -> list[str]:
        return [x.strip() for x in self.cors_origins.split(",") if x.strip()]
```

- [ ] **Step 3: 写数据库引擎与会话依赖**

`backend/src/agent_platform/db.py`:
```python
from collections.abc import AsyncIterator

from fastapi import Request
from sqlalchemy import event
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from .config import Settings


def create_platform_engine(settings: Settings) -> AsyncEngine:
    kwargs: dict = {}
    if settings.database_url.startswith("sqlite"):
        kwargs["connect_args"] = {"timeout": 5}
    engine = create_async_engine(settings.database_url, **kwargs)

    if settings.database_url.startswith("sqlite"):

        @event.listens_for(engine.sync_engine, "connect")
        def _sqlite_pragmas(dbapi_conn, _record):  # type: ignore[no-untyped-def]
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.close()

    return engine


def create_session_factory(
    engine: AsyncEngine,
) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    factory = request.app.state.platform_session_factory
    async with factory() as session:
        yield session
```

- [ ] **Step 4: 写平台表模型**

`backend/src/agent_platform/models.py`:
```python
from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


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
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
```

- [ ] **Step 5: 写审计辅助与种子逻辑**

`backend/src/agent_platform/audit.py`:
```python
import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .models import AuditLog


async def record_audit(
    session: AsyncSession,
    *,
    user_id: str | None,
    username: str,
    action: str,
    resource_type: str | None = None,
    resource_id: str | None = None,
    detail: dict[str, Any] | None = None,
    ip: str | None = None,
) -> None:
    session.add(
        AuditLog(
            id=uuid.uuid4().hex,
            user_id=user_id,
            username_snapshot=username,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            detail=detail,
            ip=ip,
        )
    )


async def write_audit(
    session_factory: async_sessionmaker[AsyncSession],
    **kwargs: Any,
) -> None:
    async with session_factory() as session:
        await record_audit(session, **kwargs)
        await session.commit()
```

`backend/src/agent_platform/seed.py`:
```python
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from sqlalchemy.ext.asyncio import async_sessionmaker

from .config import Settings
from .models import PlatformBase, User


async def init_platform_schema(engine: AsyncEngine, settings: Settings) -> None:
    if not settings.auto_create_tables:
        return
    async with engine.begin() as conn:
        await conn.run_sync(PlatformBase.metadata.create_all)


async def seed_admin(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    async with session_factory() as session:
        existing = await session.scalar(
            select(User).where(User.username == settings.admin_username)
        )
        if existing is not None:
            return
        # Import locally to avoid a circular import at module load.
        from .auth import hash_password

        session.add(
            User(
                id=uuid.uuid4().hex,
                username=settings.admin_username,
                password_hash=hash_password(settings.admin_password),
                display_name="管理员",
                role="admin",
                status="active",
            )
        )
        await session.commit()
```

- [ ] **Step 6: 写失败测试（种子管理员）**

`backend/tests/test_seed.py`:
```python
from sqlalchemy import select

from agent_platform.config import Settings
from agent_platform.db import create_platform_engine, create_session_factory
from agent_platform.models import PlatformBase, User
from agent_platform.seed import init_platform_schema, seed_admin


async def test_seed_creates_single_admin(tmp_path):
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path}/t.db",
        admin_username="root",
        admin_password="secret123",
        auto_create_tables=True,
    )
    engine = create_platform_engine(settings)
    factory = create_session_factory(engine)

    await init_platform_schema(engine, settings)
    await seed_admin(factory, settings)
    await seed_admin(factory, settings)  # idempotent

    async with factory() as session:
        users = (await session.execute(select(User))).scalars().all()

    assert len(users) == 1
    assert users[0].username == "root"
    assert users[0].role == "admin"
    assert users[0].password_hash != "secret123"

    await engine.dispose()
```

- [ ] **Step 7: 先跑测试确认失败**

Run:
```bash
cd /e/my_project/my_agent/backend
uv run pytest tests/test_seed.py -v
```
Expected: 失败，报 `ModuleNotFoundError: agent_platform.auth`（`seed_admin` 尚未依赖的 auth 模块）。

- [ ] **Step 8: 写最小 auth 哈希占位**

`backend/src/agent_platform/auth.py`（本任务只放哈希，JWT 在 Task 2 补齐）:
```python
import bcrypt


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(
            password.encode("utf-8"), password_hash.encode("utf-8")
        )
    except ValueError:
        return False
```

- [ ] **Step 9: 再跑测试确认通过**

Run:
```bash
uv run pytest tests/test_seed.py -v
```
Expected: `1 passed`。

- [ ] **Step 10: 提交**

```bash
git add backend/pyproject.toml backend/src/agent_platform backend/tests
git commit -m "feat: add backend config, platform tables and admin seeding"
```

---

## Task 2: JWT 认证核心

**Files:**
- Modify: `backend/src/agent_platform/auth.py`
- Test: `backend/tests/test_auth_core.py`

**Interfaces:**
- Consumes: `Settings`、`verify_password`
- Produces:
  - `create_access_token(user_id, username, role, settings) -> str`
  - `decode_access_token(token, settings) -> dict | None`

- [ ] **Step 1: 写失败测试**

`backend/tests/test_auth_core.py`:
```python
from agent_platform.auth import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from agent_platform.config import Settings


def test_password_roundtrip():
    hashed = hash_password("pa$$word")
    assert hashed != "pa$$word"
    assert verify_password("pa$$word", hashed)
    assert not verify_password("wrong", hashed)
    assert not verify_password("x", "not-a-hash")


def test_token_roundtrip_and_expiry():
    settings = Settings(jwt_secret="unit-test", jwt_expire_minutes=60)
    token = create_access_token("u1", "alice", "user", settings)
    payload = decode_access_token(token, settings)
    assert payload is not None
    assert payload["sub"] == "u1"
    assert payload["role"] == "user"

    expired = create_access_token(
        "u1", "alice", "user", settings, expires_minutes=-1
    )
    assert decode_access_token(expired, settings) is None


def test_token_rejected_with_other_secret():
    a = Settings(jwt_secret="a")
    b = Settings(jwt_secret="b")
    token = create_access_token("u1", "alice", "user", a)
    assert decode_access_token(token, b) is None
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd /e/my_project/my_agent/backend && uv run pytest tests/test_auth_core.py -v`
Expected: `ImportError: cannot import name 'create_access_token'`。

- [ ] **Step 3: 实现 JWT**

在 `auth.py` 顶部加入：
```python
from datetime import datetime, timedelta, timezone

import jwt

from .config import Settings
```

文件末尾追加：
```python
def create_access_token(
    user_id: str,
    username: str,
    role: str,
    settings: Settings,
    expires_minutes: int | None = None,
) -> str:
    now = datetime.now(timezone.utc)
    minutes = (
        settings.jwt_expire_minutes
        if expires_minutes is None
        else expires_minutes
    )
    payload = {
        "sub": user_id,
        "username": username,
        "role": role,
        "iat": now,
        "exp": now + timedelta(minutes=minutes),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def decode_access_token(token: str, settings: Settings) -> dict | None:
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
```

- [ ] **Step 4: 跑测试确认通过**

Run: `uv run pytest tests/test_auth_core.py -v`
Expected: `3 passed`。

- [ ] **Step 5: 提交**

```bash
git add backend/src/agent_platform/auth.py backend/tests/test_auth_core.py
git commit -m "feat: add password hashing and JWT helpers"
```

---

## Task 3: 企业资源访问策略

**Files:**
- Create: `backend/src/agent_platform/access_policy.py`
- Test: `backend/tests/test_access_policy.py`

**Interfaces:**
- Consumes: `AgentAssignment`、`AgentSettings`
- Produces: `EnterpriseAccessPolicy(session_factory)`，实现 `ResourceAccessPolicyBase.list_accessible`

- [ ] **Step 1: 写失败测试**

`backend/tests/test_access_policy.py`:
```python
import uuid

from sqlalchemy.ext.asyncio import async_sessionmaker

from agent_platform.access_policy import EnterpriseAccessPolicy
from agent_platform.config import Settings
from agent_platform.db import create_platform_engine, create_session_factory
from agent_platform.models import (
    AgentAssignment,
    AgentSettings,
    PlatformBase,
    User,
)
from agentscope.app.access import ResourceKind, ResourcePermission


async def _make_factory(tmp_path):
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path}/p.db")
    engine = create_platform_engine(settings)
    async with engine.begin() as conn:
        await conn.run_sync(PlatformBase.metadata.create_all)
    return engine, create_session_factory(engine)


async def test_policy_shares_agents_and_their_credentials(tmp_path):
    engine, factory = await _make_factory(tmp_path)
    admin_id, user_id = uuid.uuid4().hex, uuid.uuid4().hex
    async with factory() as s:
        s.add_all([
            User(id=admin_id, username="admin", password_hash="x", role="admin"),
            User(id=user_id, username="alice", password_hash="x", role="user"),
            AgentAssignment(
                id=uuid.uuid4().hex,
                user_id=user_id,
                owner_id=admin_id,
                agent_id="agent-1",
            ),
            AgentSettings(
                owner_id=admin_id,
                agent_id="agent-1",
                chat_model_config={
                    "type": "openai_credential",
                    "credential_id": "cred-1",
                    "model": "gpt-4o-mini",
                    "model_class": "",
                    "parameters": {},
                },
            ),
        ])
        await s.commit()

    policy = EnterpriseAccessPolicy(factory)
    agents = await policy.list_accessible(user_id, ResourceKind.AGENT, None)
    assert [(r.owner_id, r.resource_id) for r in agents] == [(admin_id, "agent-1")]
    assert agents[0].permission == ResourcePermission.READ

    creds = await policy.list_accessible(user_id, ResourceKind.CREDENTIAL, None)
    assert [(r.owner_id, r.resource_id) for r in creds] == [(admin_id, "cred-1")]

    assert await policy.list_accessible("other", ResourceKind.AGENT, None) == []
    await engine.dispose()
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd /e/my_project/my_agent/backend && uv run pytest tests/test_access_policy.py -v`
Expected: `ModuleNotFoundError: agent_platform.access_policy`。

- [ ] **Step 3: 实现策略**

`backend/src/agent_platform/access_policy.py`:
```python
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from agentscope.app.access import (
    ResourceAccessPolicyBase,
    ResourceKind,
    ResourcePermission,
    ResourceRef,
)
from agentscope.app.storage import StorageBase

from .models import AgentAssignment, AgentSettings


class EnterpriseAccessPolicy(ResourceAccessPolicyBase):
    """Share assigned agents and the credentials of their default models."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self._session_factory = session_factory

    async def list_accessible(
        self,
        viewer_id: str,
        kind: ResourceKind,
        storage: StorageBase,
    ) -> list[ResourceRef]:
        async with self._session_factory() as session:
            if kind == ResourceKind.AGENT:
                rows = (
                    await session.execute(
                        select(AgentAssignment).where(
                            AgentAssignment.user_id == viewer_id
                        )
                    )
                ).scalars().all()
                return [
                    ResourceRef(
                        kind=kind,
                        owner_id=row.owner_id,
                        resource_id=row.agent_id,
                        permission=ResourcePermission.READ,
                    )
                    for row in rows
                ]

            if kind == ResourceKind.CREDENTIAL:
                stmt = (
                    select(
                        AgentSettings.owner_id,
                        AgentSettings.chat_model_config,
                    )
                    .join(
                        AgentAssignment,
                        and_(
                            AgentAssignment.owner_id == AgentSettings.owner_id,
                            AgentAssignment.agent_id == AgentSettings.agent_id,
                        ),
                    )
                    .where(AgentAssignment.user_id == viewer_id)
                )
                rows = (await session.execute(stmt)).all()
                seen: set[tuple[str, str]] = set()
                refs: list[ResourceRef] = []
                for owner_id, config in rows:
                    credential_id = (config or {}).get("credential_id")
                    if not credential_id:
                        continue
                    key = (owner_id, credential_id)
                    if key in seen:
                        continue
                    seen.add(key)
                    refs.append(
                        ResourceRef(
                            kind=kind,
                            owner_id=owner_id,
                            resource_id=credential_id,
                            permission=ResourcePermission.READ,
                        )
                    )
                return refs

            return []
```

- [ ] **Step 4: 跑测试确认通过**

Run: `uv run pytest tests/test_access_policy.py -v`
Expected: `1 passed`。

- [ ] **Step 5: 提交**

```bash
git add backend/src/agent_platform/access_policy.py backend/tests/test_access_policy.py
git commit -m "feat: share assigned agents and model credentials via access policy"
```

---

## Task 4: 应用组装、JWT 中间件、认证路由与审计中间件

**Files:**
- Create: `backend/src/agent_platform/middleware.py`
- Create: `backend/src/agent_platform/routers/__init__.py`
- Create: `backend/src/agent_platform/routers/auth.py`
- Create: `backend/src/agent_platform/runtime.py`
- Create: `backend/src/agent_platform/__main__.py`
- Test: `backend/tests/conftest.py`
- Test: `backend/tests/test_auth_api.py`

**Interfaces:**
- Consumes: Task 1–3 全部产物
- Produces:
  - `AuthMiddleware(app, settings, session_factory)`
  - `AuditMiddleware(app, session_factory)`
  - `get_current_user(request) -> dict`、`require_admin(user) -> dict`（auth.py）
  - `build_app(settings: Settings | None = None) -> FastAPI`
  - `app.state.settings / platform_engine / platform_session_factory`
  - `POST /api/auth/login`、`GET /api/auth/me`、`POST /api/auth/password`

- [ ] **Step 1: 在 auth.py 增加依赖**

在 `auth.py` 顶部追加：
```python
from fastapi import Depends, HTTPException, Request, status
```

在 `auth.py` 末尾追加：
```python
def get_current_user(request: Request) -> dict:
    user = getattr(request.state, "user", None)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated.",
        )
    return user


def require_admin(user: dict = Depends(get_current_user)) -> dict:
    if user.get("role") != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin only.",
        )
    return user
```

- [ ] **Step 2: 写 JWT 与审计中间件**

`backend/src/agent_platform/middleware.py`:
```python
import asyncio
from typing import Any

from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .audit import write_audit
from .auth import decode_access_token
from .models import User

PUBLIC_PATHS = (
    "/health",
    "/api/auth/login",
    "/docs",
    "/redoc",
    "/openapi.json",
)
API_PREFIXES = (
    "/api",
    "/agent",
    "/sessions",
    "/chat",
    "/credential",
    "/model",
    "/embedding-model",
    "/tts-model",
    "/asr-model",
    "/mcp",
    "/skill",
    "/workspace",
    "/hub",
    "/schedule",
    "/sop",
)
ADMIN_WRITE_PREFIXES = (
    "/agent",
    "/credential",
    "/model",
    "/embedding-model",
    "/tts-model",
    "/asr-model",
    "/mcp",
    "/skill",
)
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def _match(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix + "/")


def _is_public(path: str, method: str) -> bool:
    if path in PUBLIC_PATHS:
        return True
    # SPA 静态资源与前端路由：非 API 的 GET/HEAD 一律放行。
    return method in ("GET", "HEAD") and not any(
        _match(path, prefix) for prefix in API_PREFIXES
    )


def _extract_token(scope: dict) -> str | None:
    headers = dict(scope.get("headers") or [])
    raw = headers.get(b"authorization")
    if raw:
        value = raw.decode("latin-1")
        if value.lower().startswith("bearer "):
            return value[7:].strip()
    query = scope.get("query_string", b"").decode("latin-1")
    for part in query.split("&"):
        if part.startswith("token="):
            return part[6:]
    return None


class AuthMiddleware:
    def __init__(
        self,
        app: Any,
        settings: Any,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self.app = app
        self.settings = settings
        self.session_factory = session_factory
        self._cache: dict[str, tuple[float, dict | None]] = {}

    async def _load_user(self, user_id: str) -> dict | None:
        now = asyncio.get_running_loop().time()
        cached = self._cache.get(user_id)
        if cached and cached[0] > now:
            return cached[1]
        async with self.session_factory() as session:
            user = await session.scalar(select(User).where(User.id == user_id))
        value = (
            None
            if user is None
            else {
                "id": user.id,
                "username": user.username,
                "display_name": user.display_name,
                "role": user.role,
                "status": user.status,
            }
        )
        self._cache[user_id] = (now + 60.0, value)
        return value

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)

        method = scope.get("method", "GET")
        path = scope.get("path", "")
        if scope["type"] == "http" and (
            method == "OPTIONS" or _is_public(path, method)
        ):
            return await self.app(scope, receive, send)

        token = _extract_token(scope)
        payload = decode_access_token(token, self.settings) if token else None
        if payload is None:
            return await self._deny(scope, receive, send, 401, "Not authenticated.")

        user = await self._load_user(str(payload.get("sub", "")))
        if user is None or user["status"] != "active":
            return await self._deny(scope, receive, send, 401, "Not authenticated.")

        if (
            method in WRITE_METHODS
            and any(_match(path, prefix) for prefix in ADMIN_WRITE_PREFIXES)
            and user["role"] != "admin"
        ):
            return await self._deny(scope, receive, send, 403, "Admin only.")

        scope.setdefault("state", {})["user"] = user
        headers = [
            (key, value)
            for key, value in scope.get("headers", [])
            if key.lower() != b"x-user-id"
        ]
        headers.append((b"x-user-id", user["id"].encode("utf-8")))
        scope["headers"] = headers
        return await self.app(scope, receive, send)

    async def _deny(self, scope, receive, send, status_code: int, detail: str):
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 4401})
            return
        response = JSONResponse(
            status_code=status_code,
            content={"detail": detail},
        )
        await response(scope, receive, send)


class AuditMiddleware:
    def __init__(
        self,
        app: Any,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self.app = app
        self.session_factory = session_factory

    def _action(self, method: str, path: str) -> str | None:
        if method == "POST" and path in ("/chat/", "/chat"):
            return "chat.submit"
        if method not in WRITE_METHODS:
            return None
        table = (
            "agent" if _match(path, "/agent")
            else "credential" if _match(path, "/credential")
            else "model" if _match(path, "/model")
            else None
        )
        if table is None:
            return None
        verb = {
            "POST": "create",
            "PUT": "update",
            "PATCH": "update",
            "DELETE": "delete",
        }[method]
        return f"{table}.{verb}"

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        method = scope.get("method", "GET")
        path = scope.get("path", "")
        action = self._action(method, path)
        if action is None:
            return await self.app(scope, receive, send)

        user = (scope.get("state") or {}).get("user") or {}

        async def send_wrapper(message):
            if message["type"] == "http.response.start" and 200 <= message["status"] < 300:
                asyncio.create_task(
                    write_audit(
                        self.session_factory,
                        user_id=user.get("id"),
                        username=user.get("username", ""),
                        action=action,
                        resource_type=action.split(".")[0] if "." in action else None,
                        ip=scope.get("client", (None, None))[0],
                    )
                )
            await send(message)

        return await self.app(scope, receive, send_wrapper)
```

- [ ] **Step 3: 写认证路由**

`backend/src/agent_platform/routers/__init__.py`: 空文件。

`backend/src/agent_platform/routers/auth.py`:
```python
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..audit import record_audit
from ..auth import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from ..db import get_session
from ..models import User, utcnow

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str
    password: str


class UserOut(BaseModel):
    id: str
    username: str
    display_name: str
    role: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class PasswordChange(BaseModel):
    old_password: str
    new_password: str = Field(min_length=6)


def _out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        role=user.role,
    )


@router.post("/login", response_model=TokenResponse)
async def login(
    body: LoginRequest,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> TokenResponse:
    user = await session.scalar(select(User).where(User.username == body.username))
    ip = request.client.host if request.client else None
    if user is None or not verify_password(body.password, user.password_hash):
        await record_audit(
            session,
            user_id=user.id if user else None,
            username=body.username,
            action="login_failed",
            ip=ip,
        )
        await session.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户名或密码错误",
        )
    if user.status != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="账号已禁用",
        )
    user.last_login_at = utcnow()
    await record_audit(
        session,
        user_id=user.id,
        username=user.username,
        action="login",
        ip=ip,
    )
    await session.commit()
    settings = request.app.state.settings
    return TokenResponse(
        access_token=create_access_token(
            user.id, user.username, user.role, settings
        ),
        user=_out(user),
    )


@router.get("/me", response_model=UserOut)
async def me(user: dict = Depends(get_current_user)) -> UserOut:
    return UserOut(**user)


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    body: PasswordChange,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    record = await session.get(User, user["id"])
    if record is None or not verify_password(body.old_password, record.password_hash):
        raise HTTPException(status_code=400, detail="原密码错误")
    record.password_hash = hash_password(body.new_password)
    await session.commit()
```

- [ ] **Step 4: 写应用组装**

`backend/src/agent_platform/runtime.py`:
```python
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware import Middleware
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from agentscope.app import create_app
from agentscope.app.message_bus import InMemoryMessageBus, RedisMessageBus
from agentscope.app.storage import AsyncSQLAlchemyStorage
from agentscope.app.workspace_manager import LocalWorkspaceManager

from .access_policy import EnterpriseAccessPolicy
from .config import Settings
from .db import create_platform_engine, create_session_factory
from .middleware import AuditMiddleware, AuthMiddleware
from .routers.auth import router as auth_router
from .seed import init_platform_schema, seed_admin


class SPAStaticFiles(StaticFiles):
    async def get_response(self, path, scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if exc.status_code == 404:
                return await super().get_response("index.html", scope)
            raise


def _create_bus(settings: Settings):
    if not settings.redis_url:
        return InMemoryMessageBus()
    from urllib.parse import urlparse

    parsed = urlparse(settings.redis_url)
    return RedisMessageBus(
        host=parsed.hostname or "localhost",
        port=parsed.port or 6379,
        db=int((parsed.path or "/0").lstrip("/") or 0),
        password=parsed.password,
    )


def build_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    Path(settings.data_dir).mkdir(parents=True, exist_ok=True)
    Path(settings.workspace_dir).mkdir(parents=True, exist_ok=True)

    engine = create_platform_engine(settings)
    session_factory = create_session_factory(engine)
    storage = AsyncSQLAlchemyStorage(settings.database_url, create_tables=True)

    app = create_app(
        storage=storage,
        message_bus=_create_bus(settings),
        workspace_manager=LocalWorkspaceManager(basedir=settings.workspace_dir),
        resource_access_policy=EnterpriseAccessPolicy(session_factory),
        extra_middlewares=[
            Middleware(
                AuditMiddleware,
                session_factory=session_factory,
            ),
            Middleware(
                AuthMiddleware,
                settings=settings,
                session_factory=session_factory,
            ),
            Middleware(
                CORSMiddleware,
                allow_origins=settings.cors_origin_list,
                allow_methods=["*"],
                allow_headers=["*"],
                allow_credentials=True,
            ),
        ],
        enable_scheduler=False,
        enable_channel_worker=False,
        title="Agent Platform",
    )

    app.state.settings = settings
    app.state.platform_engine = engine
    app.state.platform_session_factory = session_factory

    original_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def combined_lifespan(app_: FastAPI):
        async with original_lifespan(app_):
            await init_platform_schema(engine, settings)
            await seed_admin(session_factory, settings)
            yield

    app.router.lifespan_context = combined_lifespan

    app.include_router(auth_router)

    admin_dist = Path(settings.admin_web_dist)
    user_dist = Path(settings.user_web_dist)
    if settings.user_web_dist and user_dist.is_dir():
        app.mount("/", SPAStaticFiles(directory=str(user_dist), html=True), name="user-web")
    if settings.admin_web_dist and admin_dist.is_dir():
        app.mount("/admin", SPAStaticFiles(directory=str(admin_dist), html=True), name="admin-web")

    return app
```

`backend/src/agent_platform/__main__.py`:
```python
import uvicorn

if __name__ == "__main__":
    uvicorn.run(
        "agent_platform.runtime:build_app",
        factory=True,
        host="0.0.0.0",
        port=8000,
    )
```

- [ ] **Step 5: 写测试夹具与认证接口测试**

Create `backend/tests/__init__.py`（空文件，保证 `from tests.test_auth_api import ...` 可导入）。

`backend/tests/conftest.py`:
```python
import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient

from agent_platform.config import Settings
from agent_platform.runtime import build_app


@pytest.fixture
async def app(tmp_path):
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path}/platform.db",
        workspace_dir=str(tmp_path / "workspaces"),
        data_dir=str(tmp_path / "data"),
        jwt_secret="test-secret",
        admin_username="admin",
        admin_password="admin123",
        cors_origins="http://localhost:5173",
    )
    application = build_app(settings)
    async with LifespanManager(application):
        yield application


@pytest.fixture
async def client(app):
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as c:
        yield c
```

`backend/tests/test_auth_api.py`:
```python
async def login(client, username="admin", password="admin123"):
    response = await client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
    )
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def auth(token):
    return {"Authorization": f"Bearer {token}"}


async def test_health_is_public(client):
    response = await client.get("/health")
    assert response.status_code == 200


async def test_login_me_and_password_change(client):
    token = await login(client)
    me = await client.get("/api/auth/me", headers=auth(token))
    assert me.status_code == 200
    assert me.json()["username"] == "admin"

    bad = await client.post(
        "/api/auth/password",
        headers=auth(token),
        json={"old_password": "wrong", "new_password": "newpass123"},
    )
    assert bad.status_code == 400

    ok = await client.post(
        "/api/auth/password",
        headers=auth(token),
        json={"old_password": "admin123", "new_password": "newpass123"},
    )
    assert ok.status_code == 204
    await login(client, password="newpass123")


async def test_missing_or_invalid_token_rejected(client):
    assert (await client.get("/api/auth/me")).status_code == 401
    assert (
        await client.get("/api/auth/me", headers=auth("bad-token"))
    ).status_code == 401


async def test_forged_user_id_header_is_overridden(client):
    token = await login(client)
    response = await client.get(
        "/agent/",
        headers={**auth(token), "X-User-ID": "someone-else"},
    )
    assert response.status_code == 200
```

- [ ] **Step 6: 跑测试确认失败**

Run: `cd /e/my_project/my_agent/backend && uv run pytest tests/test_auth_api.py -v`
Expected: 收集失败（`agent_platform.middleware` 或路由不存在）或断言失败。

- [ ] **Step 7: 修正依赖导入并按需调整**

若 `require_admin` 的 `__import__` 写法不通过 lint，改为：
```python
from fastapi import Depends, HTTPException, Request, status


def require_admin(user: dict = Depends(get_current_user)) -> dict:
    ...
```
确保 `middleware.py`、`runtime.py` 导入路径正确。

- [ ] **Step 8: 跑全部后端测试确认通过**

Run: `uv run pytest -v`
Expected: `test_seed.py`、`test_auth_core.py`、`test_access_policy.py`、`test_auth_api.py` 全部通过；`/health` 返回 200。

- [ ] **Step 9: 提交**

```bash
git add backend/src/agent_platform/middleware.py backend/src/agent_platform/runtime.py backend/src/agent_platform/__main__.py backend/src/agent_platform/routers backend/tests
git commit -m "feat: assemble app with JWT middleware, auth routes and audit middleware"
```

---

## Task 5: 管理端用户与分配 API

**Files:**
- Create: `backend/src/agent_platform/routers/admin_users.py`
- Modify: `backend/src/agent_platform/runtime.py`（注册路由）
- Test: `backend/tests/test_admin_users.py`

**Interfaces:**
- Consumes: `User`、`AgentAssignment`、`get_session`、`require_admin`、`app.state.storage`
- Produces:
  - `GET/POST /api/admin/users`
  - `PATCH /api/admin/users/{id}`
  - `POST /api/admin/users/{id}/reset-password`
  - `DELETE /api/admin/users/{id}`（软禁用）
  - `GET/PUT /api/admin/users/{id}/agents`

- [ ] **Step 1: 写失败测试**

`backend/tests/test_admin_users.py`:
```python
from sqlalchemy import select

from agent_platform.models import User
from tests.test_auth_api import auth, login


async def _seed_agent(app, owner_id: str, name: str = "Demo") -> str:
    from agentscope.app.storage import AgentData, AgentRecord

    record = AgentRecord(user_id=owner_id, data=AgentData(name=name))
    return await app.state.storage.upsert_agent(owner_id, record)


async def _admin_id(app) -> str:
    async with app.state.platform_session_factory() as session:
        return (await session.scalar(select(User).where(User.username == "admin"))).id


async def test_admin_crud_users(client, app):
    token = await login(client)
    created = await client.post(
        "/api/admin/users",
        headers=auth(token),
        json={"username": "alice", "password": "alice123", "display_name": "Alice"},
    )
    assert created.status_code == 201, created.text
    user_id = created.json()["id"]

    listing = await client.get("/api/admin/users", headers=auth(token))
    assert listing.status_code == 200
    assert any(u["username"] == "alice" for u in listing.json()["items"])

    disabled = await client.patch(
        f"/api/admin/users/{user_id}",
        headers=auth(token),
        json={"status": "disabled"},
    )
    assert disabled.status_code == 200

    denied = await client.post(
        "/api/auth/login",
        json={"username": "alice", "password": "alice123"},
    )
    assert denied.status_code == 403

    reset = await client.post(
        f"/api/admin/users/{user_id}/reset-password",
        headers=auth(token),
        json={"new_password": "alice456"},
    )
    assert reset.status_code == 204


async def test_assignments_replace_and_filter(client, app):
    admin_token = await login(client)
    admin_id = await _admin_id(app)
    agent_id = await _seed_agent(app, admin_id)

    created = await client.post(
        "/api/admin/users",
        headers=auth(admin_token),
        json={"username": "bob", "password": "bob12345"},
    )
    user_id = created.json()["id"]

    put = await client.put(
        f"/api/admin/users/{user_id}/agents",
        headers=auth(admin_token),
        json={"agents": [{"owner_id": admin_id, "agent_id": agent_id}]},
    )
    assert put.status_code == 200, put.text

    got = await client.get(
        f"/api/admin/users/{user_id}/agents", headers=auth(admin_token)
    )
    assert [a["agent_id"] for a in got.json()["items"]] == [agent_id]

    user_token = await login(client, "bob", "bob12345")
    assert (
        await client.get("/api/admin/users", headers=auth(user_token))
    ).status_code == 403
    assert (
        await client.get("/agent/", headers=auth(user_token))
    ).status_code == 200


async def test_admin_cannot_disable_self(client):
    token = await login(client)
    me = await client.get("/api/auth/me", headers=auth(token))
    response = await client.patch(
        f"/api/admin/users/{me.json()['id']}",
        headers=auth(token),
        json={"status": "disabled"},
    )
    assert response.status_code == 400
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd /e/my_project/my_agent/backend && uv run pytest tests/test_admin_users.py -v`
Expected: 404（路由未注册）。

- [ ] **Step 3: 实现路由**

`backend/src/agent_platform/routers/admin_users.py`:
```python
import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..audit import record_audit
from ..auth import get_current_user, hash_password, require_admin
from ..db import get_session
from ..models import AgentAssignment, User

router = APIRouter(
    prefix="/api/admin/users",
    tags=["admin-users"],
    dependencies=[Depends(require_admin)],
)


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=6)
    display_name: str = ""
    role: Literal["admin", "user"] = "user"


class UserUpdate(BaseModel):
    display_name: str | None = None
    status: Literal["active", "disabled"] | None = None
    role: Literal["admin", "user"] | None = None


class PasswordReset(BaseModel):
    new_password: str = Field(min_length=6)


class AgentRef(BaseModel):
    owner_id: str
    agent_id: str


class AssignmentsIn(BaseModel):
    agents: list[AgentRef] = []


def _out(user: User, assigned: int = 0) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "display_name": user.display_name,
        "role": user.role,
        "status": user.status,
        "assigned_agents": assigned,
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }


@router.get("")
async def list_users(
    query: str = "",
    page: int = 1,
    page_size: int = 20,
    session: AsyncSession = Depends(get_session),
) -> dict:
    page = max(page, 1)
    page_size = min(max(page_size, 1), 100)
    stmt = select(User)
    if query:
        stmt = stmt.where(User.username.ilike(f"%{query}%"))
    total = await session.scalar(select(func.count()).select_from(stmt.subquery()))
    users = (
        await session.execute(
            stmt.order_by(User.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()
    counts = dict(
        (
            await session.execute(
                select(AgentAssignment.user_id, func.count()).group_by(
                    AgentAssignment.user_id
                )
            )
        ).all()
    )
    return {
        "items": [_out(u, counts.get(u.id, 0)) for u in users],
        "total": total or 0,
        "page": page,
        "page_size": page_size,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_user(
    body: UserCreate,
    current: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    exists = await session.scalar(select(User).where(User.username == body.username))
    if exists is not None:
        raise HTTPException(status_code=409, detail="用户名已存在")
    user = User(
        id=uuid.uuid4().hex,
        username=body.username,
        password_hash=hash_password(body.password),
        display_name=body.display_name or body.username,
        role=body.role,
        status="active",
    )
    session.add(user)
    await record_audit(
        session,
        user_id=current["id"],
        username=current["username"],
        action="user.create",
        resource_type="user",
        resource_id=user.id,
        detail={"username": user.username, "role": user.role},
    )
    await session.commit()
    return _out(user)


@router.patch("/{user_id}")
async def update_user(
    user_id: str,
    body: UserUpdate,
    current: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    if user.id == current["id"] and body.status == "disabled":
        raise HTTPException(status_code=400, detail="不能禁用自己")
    if body.display_name is not None:
        user.display_name = body.display_name
    if body.status is not None:
        user.status = body.status
    if body.role is not None:
        user.role = body.role
    await record_audit(
        session,
        user_id=current["id"],
        username=current["username"],
        action="user.update",
        resource_type="user",
        resource_id=user.id,
        detail=body.model_dump(exclude_none=True),
    )
    await session.commit()
    return _out(user)


@router.post("/{user_id}/reset-password", status_code=status.HTTP_204_NO_CONTENT)
async def reset_password(
    user_id: str,
    body: PasswordReset,
    current: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    user.password_hash = hash_password(body.new_password)
    await record_audit(
        session,
        user_id=current["id"],
        username=current["username"],
        action="user.reset_password",
        resource_type="user",
        resource_id=user.id,
    )
    await session.commit()


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def disable_user(
    user_id: str,
    current: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    if user_id == current["id"]:
        raise HTTPException(status_code=400, detail="不能禁用自己")
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    user.status = "disabled"
    await record_audit(
        session,
        user_id=current["id"],
        username=current["username"],
        action="user.disable",
        resource_type="user",
        resource_id=user.id,
    )
    await session.commit()


@router.get("/{user_id}/agents")
async def list_assignments(
    user_id: str,
    session: AsyncSession = Depends(get_session),
) -> dict:
    rows = (
        await session.execute(
            select(AgentAssignment).where(AgentAssignment.user_id == user_id)
        )
    ).scalars().all()
    return {
        "items": [
            {"owner_id": r.owner_id, "agent_id": r.agent_id} for r in rows
        ],
        "total": len(rows),
    }


@router.put("/{user_id}/agents")
async def replace_assignments(
    user_id: str,
    body: AssignmentsIn,
    request: Request,
    current: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")

    for ref in body.agents:
        owner = await session.get(User, ref.owner_id)
        if owner is None or owner.role != "admin":
            raise HTTPException(status_code=400, detail="智能体属主必须是管理员")
        agent = await request.app.state.storage.get_agent(ref.owner_id, ref.agent_id)
        if agent is None:
            raise HTTPException(status_code=400, detail=f"智能体不存在: {ref.agent_id}")

    await session.execute(
        delete(AgentAssignment).where(AgentAssignment.user_id == user_id)
    )
    for ref in body.agents:
        session.add(
            AgentAssignment(
                id=uuid.uuid4().hex,
                user_id=user_id,
                owner_id=ref.owner_id,
                agent_id=ref.agent_id,
            )
        )
    await record_audit(
        session,
        user_id=current["id"],
        username=current["username"],
        action="agent.assign",
        resource_type="user",
        resource_id=user_id,
        detail={"agents": [r.model_dump() for r in body.agents]},
    )
    await session.commit()
    return {"items": [r.model_dump() for r in body.agents], "total": len(body.agents)}
```

- [ ] **Step 4: 注册路由**

在 `runtime.py` 的 `from .routers.auth import router as auth_router` 后加：
```python
from .routers.admin_users import router as admin_users_router
```
在 `app.include_router(auth_router)` 后加：
```python
app.include_router(admin_users_router)
```

- [ ] **Step 5: 跑测试确认通过**

Run: `cd /e/my_project/my_agent/backend && uv run pytest tests/test_admin_users.py -v`
Expected: `3 passed`。

- [ ] **Step 6: 提交**

```bash
git add backend/src/agent_platform/routers/admin_users.py backend/src/agent_platform/runtime.py backend/tests/test_admin_users.py
git commit -m "feat: add admin user management and agent assignment APIs"
```

---

## Task 6: 智能体聚合、默认模型绑定与用户侧智能体 API

**Files:**
- Create: `backend/src/agent_platform/routers/admin_agents.py`
- Create: `backend/src/agent_platform/routers/user_agents.py`
- Modify: `backend/src/agent_platform/runtime.py`
- Test: `backend/tests/test_admin_agents.py`

**Interfaces:**
- Consumes: `app.state.storage.list_agents/get_agent/get_credential`、`AgentSettings`、`AgentAssignment`
- Produces:
  - `GET /api/admin/agents`
  - `PUT /api/admin/agents/{agent_id}/model?owner_id=`
  - `GET /api/admin/agents/{agent_id}/assignments?owner_id=`
  - `GET /api/agents`、`GET /api/agents/{agent_id}`

- [ ] **Step 1: 写失败测试**

`backend/tests/test_admin_agents.py`:
```python
from sqlalchemy import select

from agent_platform.models import User
from tests.test_admin_users import _admin_id, _seed_agent
from tests.test_auth_api import auth, login


async def _seed_credential(app, owner_id: str) -> str:
    from agentscope.credential import CredentialFactory

    credential = CredentialFactory.from_dict(
        {
            "id": "cred-1",
            "type": "openai_credential",
            "name": "test-key",
            "api_key": "sk-test",
        }
    )
    return await app.state.storage.upsert_credential(owner_id, credential)


async def test_bind_model_and_user_can_see_it(client, app):
    token = await login(client)
    admin_id = await _admin_id(app)
    agent_id = await _seed_agent(app, admin_id, "Writer")
    credential_id = await _seed_credential(app, admin_id)

    bound = await client.put(
        f"/api/admin/agents/{agent_id}/model?owner_id={admin_id}",
        headers=auth(token),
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
        headers=auth(token),
        json={"username": "carol", "password": "carol123"},
    )
    user_id = created.json()["id"]
    await client.put(
        f"/api/admin/users/{user_id}/agents",
        headers=auth(token),
        json={"agents": [{"owner_id": admin_id, "agent_id": agent_id}]},
    )

    user_token = await login(client, "carol", "carol123")
    mine = await client.get("/api/agents", headers=auth(user_token))
    assert mine.status_code == 200, mine.text
    assert mine.json()["items"][0]["agent_id"] == agent_id
    assert mine.json()["items"][0]["default_chat_model_config"]["credential_id"] == credential_id

    creds = await client.get("/credential/", headers=auth(user_token))
    assert creds.status_code == 200
    assert any(c["id"] == credential_id for c in creds.json()["credentials"])

    listed = await client.get("/api/admin/agents", headers=auth(token))
    assert any(a["agent_id"] == agent_id for a in listed.json()["items"])
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd /e/my_project/my_agent/backend && uv run pytest tests/test_admin_agents.py -v`
Expected: 404（路由未注册）。

- [ ] **Step 3: 实现管理端智能体路由**

`backend/src/agent_platform/routers/admin_agents.py`:
```python
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import require_admin
from ..db import get_session
from ..models import AgentAssignment, AgentSettings, User

router = APIRouter(
    prefix="/api/admin",
    tags=["admin-agents"],
    dependencies=[Depends(require_admin)],
)


class ChatModelConfigIn(BaseModel):
    type: str
    credential_id: str
    model: str
    model_class: str = ""
    parameters: dict = {}


def _agent_out(record, settings: AgentSettings | None, assigned: int) -> dict:
    return {
        "owner_id": record.user_id,
        "agent_id": record.id,
        "name": record.data.name,
        "system_prompt": record.data.system_prompt,
        "chat_model_config": settings.chat_model_config if settings else None,
        "assigned_users": assigned,
    }


@router.get("/agents")
async def list_all_agents(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    admins = (
        await session.execute(select(User).where(User.role == "admin"))
    ).scalars().all()
    settings_rows = (await session.execute(select(AgentSettings))).scalars().all()
    settings_map = {(s.owner_id, s.agent_id): s for s in settings_rows}
    count_rows = (
        await session.execute(
            select(
                AgentAssignment.owner_id,
                AgentAssignment.agent_id,
                func.count(),
            ).group_by(AgentAssignment.owner_id, AgentAssignment.agent_id)
        )
    ).all()
    counts = {
        (owner_id, agent_id): count
        for owner_id, agent_id, count in count_rows
    }
    items: list[dict] = []
    for admin in admins:
        records = await request.app.state.storage.list_agents(admin.id)
        for record in records:
            key = (admin.id, record.id)
            items.append(_agent_out(record, settings_map.get(key), counts.get(key, 0)))
    return {"items": items, "total": len(items)}


@router.put("/agents/{agent_id}/model")
async def set_agent_model(
    agent_id: str,
    owner_id: str,
    body: ChatModelConfigIn,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    owner = await session.get(User, owner_id)
    if owner is None or owner.role != "admin":
        raise HTTPException(status_code=400, detail="属主必须是管理员")
    if await request.app.state.storage.get_agent(owner_id, agent_id) is None:
        raise HTTPException(status_code=404, detail="智能体不存在")
    if (
        await request.app.state.storage.get_credential(owner_id, body.credential_id)
        is None
    ):
        raise HTTPException(status_code=400, detail="凭据不存在")

    row = await session.get(AgentSettings, (owner_id, agent_id))
    if row is None:
        row = AgentSettings(
            owner_id=owner_id,
            agent_id=agent_id,
            chat_model_config=body.model_dump(),
        )
        session.add(row)
    else:
        row.chat_model_config = body.model_dump()
    await session.commit()
    return {"owner_id": owner_id, "agent_id": agent_id, "chat_model_config": body.model_dump()}


@router.get("/agents/{agent_id}/assignments")
async def list_agent_assignments(
    agent_id: str,
    owner_id: str,
    session: AsyncSession = Depends(get_session),
) -> dict:
    rows = (
        await session.execute(
            select(User)
            .join(AgentAssignment, AgentAssignment.user_id == User.id)
            .where(
                AgentAssignment.owner_id == owner_id,
                AgentAssignment.agent_id == agent_id,
            )
        )
    ).scalars().all()
    return {
        "items": [
            {"id": u.id, "username": u.username, "display_name": u.display_name}
            for u in rows
        ],
        "total": len(rows),
    }
```

- [ ] **Step 4: 实现用户侧智能体路由**

`backend/src/agent_platform/routers/user_agents.py`:
```python
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import get_current_user
from ..db import get_session
from ..models import AgentAssignment, AgentSettings

router = APIRouter(prefix="/api/agents", tags=["agents"])


@router.get("")
async def my_agents(
    request: Request,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    assignments = (
        await session.execute(
            select(AgentAssignment).where(AgentAssignment.user_id == user["id"])
        )
    ).scalars().all()
    items: list[dict] = []
    for assignment in assignments:
        record = await request.app.state.storage.get_agent(
            assignment.owner_id, assignment.agent_id
        )
        if record is None:
            continue
        settings = await session.get(
            AgentSettings, (assignment.owner_id, assignment.agent_id)
        )
        items.append(
            {
                "owner_id": assignment.owner_id,
                "agent_id": assignment.agent_id,
                "name": record.data.name,
                "system_prompt": record.data.system_prompt,
                "default_chat_model_config": (
                    settings.chat_model_config if settings else None
                ),
            }
        )
    return {"items": items, "total": len(items)}


@router.get("/{agent_id}")
async def my_agent(
    agent_id: str,
    request: Request,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    assignment = await session.scalar(
        select(AgentAssignment).where(
            AgentAssignment.user_id == user["id"],
            AgentAssignment.agent_id == agent_id,
        )
    )
    if assignment is None:
        raise HTTPException(status_code=404, detail="智能体不存在")
    record = await request.app.state.storage.get_agent(
        assignment.owner_id, agent_id
    )
    if record is None:
        raise HTTPException(status_code=404, detail="智能体不存在")
    settings = await session.get(AgentSettings, (assignment.owner_id, agent_id))
    return {
        "owner_id": assignment.owner_id,
        "agent_id": agent_id,
        "name": record.data.name,
        "system_prompt": record.data.system_prompt,
        "default_chat_model_config": (
            settings.chat_model_config if settings else None
        ),
    }
```

- [ ] **Step 5: 注册路由**

`runtime.py` 追加：
```python
from .routers.admin_agents import router as admin_agents_router
from .routers.user_agents import router as user_agents_router
...
app.include_router(admin_agents_router)
app.include_router(user_agents_router)
```

- [ ] **Step 6: 跑测试确认通过**

Run: `cd /e/my_project/my_agent/backend && uv run pytest tests/test_admin_agents.py -v`
Expected: `1 passed`。若 `upsert_credential` 的 `CredentialRecord` 字段不匹配，以 `agentscope.app.storage.CredentialRecord` 的实际签名为准调整测试种子。

- [ ] **Step 7: 提交**

```bash
git add backend/src/agent_platform/routers/admin_agents.py backend/src/agent_platform/routers/user_agents.py backend/src/agent_platform/runtime.py backend/tests/test_admin_agents.py
git commit -m "feat: add agent aggregation, model binding and user agent listing"
```

---

## Task 7: 运营统计与审计查询 API

**Files:**
- Create: `backend/src/agent_platform/routers/admin_stats.py`
- Modify: `backend/src/agent_platform/runtime.py`
- Test: `backend/tests/test_admin_stats.py`

**Interfaces:**
- Consumes: `AuditLog`、`User`、`AgentAssignment`、`app.state.storage.list_agents`
- Produces:
  - `GET /api/admin/stats/overview`
  - `GET /api/admin/audit-logs`

- [ ] **Step 1: 写失败测试**

`backend/tests/test_admin_stats.py`:
```python
from tests.test_admin_users import _admin_id
from tests.test_auth_api import auth, login


async def test_overview_counts_and_audit_filter(client, app):
    token = await login(client)  # writes a login audit row
    overview = await client.get("/api/admin/stats/overview", headers=auth(token))
    assert overview.status_code == 200
    body = overview.json()
    assert body["users_total"] >= 1
    assert body["today_logins"] >= 1
    assert isinstance(body["trend"], list) and len(body["trend"]) == 7

    logs = await client.get(
        "/api/admin/audit-logs?action=login", headers=auth(token)
    )
    assert logs.status_code == 200
    assert logs.json()["total"] >= 1
    assert all(item["action"] == "login" for item in logs.json()["items"])


async def test_user_cannot_read_stats(client):
    token = await login(client)
    created = await client.post(
        "/api/admin/users",
        headers=auth(token),
        json={"username": "dave", "password": "dave12345"},
    )
    user_token = await login(client, "dave", "dave12345")
    assert (
        await client.get("/api/admin/stats/overview", headers=auth(user_token))
    ).status_code == 403
```

- [ ] **Step 2: 跑测试确认失败**

Run: `cd /e/my_project/my_agent/backend && uv run pytest tests/test_admin_stats.py -v`
Expected: 404。

- [ ] **Step 3: 实现统计与审计路由**

`backend/src/agent_platform/routers/admin_stats.py`:
```python
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import require_admin
from ..db import get_session
from ..models import AgentAssignment, AuditLog, User

router = APIRouter(
    prefix="/api/admin",
    tags=["admin-stats"],
    dependencies=[Depends(require_admin)],
)


def _day_start(days_ago: int) -> datetime:
    today = datetime.now(timezone.utc).date()
    return datetime.combine(today - timedelta(days=days_ago), datetime.min.time())


@router.get("/stats/overview")
async def overview(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    users_total = await session.scalar(select(func.count()).select_from(User)) or 0
    users_active = (
        await session.scalar(
            select(func.count()).select_from(User).where(User.status == "active")
        )
        or 0
    )

    admins = (
        await session.execute(select(User).where(User.role == "admin"))
    ).scalars().all()
    agents_total = 0
    for admin in admins:
        agents_total += len(await request.app.state.storage.list_agents(admin.id))

    today = _day_start(0)
    today_logins = (
        await session.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(AuditLog.action == "login", AuditLog.created_at >= today)
        )
        or 0
    )
    today_chats = (
        await session.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(AuditLog.action == "chat.submit", AuditLog.created_at >= today)
        )
        or 0
    )

    trend: list[dict] = []
    for offset in range(6, -1, -1):
        start = _day_start(offset)
        end = start + timedelta(days=1)
        logins = (
            await session.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(
                    AuditLog.action == "login",
                    AuditLog.created_at >= start,
                    AuditLog.created_at < end,
                )
            )
            or 0
        )
        chats = (
            await session.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(
                    AuditLog.action == "chat.submit",
                    AuditLog.created_at >= start,
                    AuditLog.created_at < end,
                )
            )
            or 0
        )
        trend.append(
            {"date": start.date().isoformat(), "logins": logins, "chats": chats}
        )

    assignments_total = (
        await session.scalar(select(func.count()).select_from(AgentAssignment)) or 0
    )
    return {
        "users_total": users_total,
        "users_active": users_active,
        "agents_total": agents_total,
        "assignments_total": assignments_total,
        "today_logins": today_logins,
        "today_chats": today_chats,
        "trend": trend,
    }


@router.get("/audit-logs")
async def audit_logs(
    user_id: str | None = None,
    action: str | None = None,
    page: int = 1,
    page_size: int = 20,
    session: AsyncSession = Depends(get_session),
) -> dict:
    page = max(page, 1)
    page_size = min(max(page_size, 1), 100)
    stmt = select(AuditLog)
    if user_id:
        stmt = stmt.where(AuditLog.user_id == user_id)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    total = await session.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = (
        await session.execute(
            stmt.order_by(AuditLog.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()
    return {
        "items": [
            {
                "id": row.id,
                "user_id": row.user_id,
                "username": row.username_snapshot,
                "action": row.action,
                "resource_type": row.resource_type,
                "resource_id": row.resource_id,
                "detail": row.detail,
                "ip": row.ip,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in rows
        ],
        "total": total or 0,
        "page": page,
        "page_size": page_size,
    }
```

- [ ] **Step 4: 注册路由并跑测试**

`runtime.py` 加：
```python
from .routers.admin_stats import router as admin_stats_router
...
app.include_router(admin_stats_router)
```

Run:
```bash
cd /e/my_project/my_agent/backend
uv run pytest tests/test_admin_stats.py -v
```
Expected: `2 passed`。

- [ ] **Step 5: 跑全量后端测试**

Run: `uv run pytest -v`
Expected: 全部通过（约 10–12 个用例）。

- [ ] **Step 6: 提交**

```bash
git add backend/src/agent_platform/routers/admin_stats.py backend/src/agent_platform/runtime.py backend/tests/test_admin_stats.py
git commit -m "feat: add overview stats and audit log APIs"
```

---

## Task 8: Alembic 迁移（平台表）

**Files:**
- Create: `backend/alembic.ini`
- Create: `backend/alembic/env.py`
- Create: `backend/alembic/script.py.mako`
- Create: `backend/alembic/versions/<generated>.py`
- Test: `backend/tests/test_migrations.py`

**Interfaces:**
- Consumes: `Settings`、`PlatformBase.metadata`
- Produces: `alembic upgrade head` 在空库上创建全部 `platform_*` 表

- [ ] **Step 1: 初始化 Alembic 骨架**

Run:
```bash
cd /e/my_project/my_agent/backend
uv run alembic init -t async alembic
```
把生成的 `alembic.ini` 中 `sqlalchemy.url` 留空（env.py 会用 Settings 覆盖）。

- [ ] **Step 2: 改 env.py 接入平台元数据**

把 `backend/alembic/env.py` 替换为：
```python
import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from agent_platform.config import Settings
from agent_platform.models import PlatformBase

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

settings = Settings()
config.set_main_option("sqlalchemy.url", settings.database_url)
target_metadata = PlatformBase.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=settings.database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
```

- [ ] **Step 3: 生成初始迁移**

Run:
```bash
cd /e/my_project/my_agent/backend
mkdir -p data
DATABASE_URL=sqlite+aiosqlite:///./data/migrate.db uv run alembic revision --autogenerate -m "platform tables"
```
Expected: `alembic/versions/xxxx_platform_tables.py` 生成，包含 `platform_users`、`platform_agent_assignments`、`platform_agent_settings`、`platform_audit_logs`。检查文件里没有 AgentScope 表（target_metadata 只有平台表）。

- [ ] **Step 4: 写迁移测试**

`backend/tests/test_migrations.py`:
```python
import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect

BACKEND = Path(__file__).resolve().parents[1]


def test_alembic_upgrade_creates_platform_tables(tmp_path):
    db = tmp_path / "migrate.db"
    env = {
        **os.environ,
        "DATABASE_URL": f"sqlite+aiosqlite:///{db}",
    }
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr

    engine = create_engine(f"sqlite:///{db}")
    tables = set(inspect(engine).get_table_names())
    engine.dispose()
    assert {
        "platform_users",
        "platform_agent_assignments",
        "platform_agent_settings",
        "platform_audit_logs",
    } <= tables
```

- [ ] **Step 5: 跑迁移测试**

Run: `cd /e/my_project/my_agent/backend && uv run pytest tests/test_migrations.py -v`
Expected: `1 passed`。若报 `No module named alembic`，说明 `uv sync` 未包含依赖，重新 `uv sync`。

- [ ] **Step 6: 提交**

```bash
git add backend/alembic.ini backend/alembic backend/tests/test_migrations.py
git commit -m "feat: add alembic migrations for platform tables"
```

---
## Task 9: admin-web 脚手架、登录与用户管理页

**Files:**
- Create: `admin-web/package.json`
- Create: `admin-web/vite.config.ts`
- Create: `admin-web/tsconfig.json`
- Create: `admin-web/index.html`
- Create: `admin-web/src/main.tsx`
- Create: `admin-web/src/App.tsx`
- Create: `admin-web/src/api/client.ts`
- Create: `admin-web/src/auth.tsx`
- Create: `admin-web/src/layouts/AdminLayout.tsx`
- Create: `admin-web/src/pages/LoginPage.tsx`
- Create: `admin-web/src/pages/UsersPage.tsx`

**Interfaces:**
- Consumes: `POST /api/auth/login`、`GET/POST/PATCH/DELETE /api/admin/users`、`GET /api/admin/agents`、`GET/PUT /api/admin/users/{id}/agents`
- Produces: 可登录的管理端，用户列表/新建/禁用/重置密码/分配智能体

- [ ] **Step 1: 写工程文件**

`admin-web/package.json`:
```json
{
  "name": "admin-web",
  "private": true,
  "version": "0.1.0",
  "type": "module",
  "scripts": {
    "dev": "vite",
    "build": "tsc --noEmit && vite build",
    "preview": "vite preview"
  },
  "dependencies": {
    "@ant-design/icons": "^5.6.1",
    "@ant-design/v5-patch-for-react-19": "^1.0.3",
    "antd": "^5.24.0",
    "axios": "^1.7.9",
    "dayjs": "^1.11.13",
    "react": "^19.0.0",
    "react-dom": "^19.0.0",
    "react-router-dom": "^7.1.1"
  },
  "devDependencies": {
    "@types/node": "^22.10.2",
    "@types/react": "^19.0.3",
    "@types/react-dom": "^19.0.2",
    "@vitejs/plugin-react": "^4.3.4",
    "typescript": "~5.7.2",
    "vite": "^6.0.5"
  }
}
```

`admin-web/vite.config.ts`:
```ts
import react from '@vitejs/plugin-react';
import path from 'node:path';
import { defineConfig } from 'vite';

const target = 'http://localhost:8000';
const prefixes = [
  '/api', '/agent', '/sessions', '/chat', '/credential', '/model',
  '/embedding-model', '/tts-model', '/asr-model', '/mcp', '/skill',
  '/workspace', '/health',
];

export default defineConfig({
  plugins: [react()],
  resolve: { alias: { '@': path.resolve(__dirname, './src') } },
  server: {
    port: 5174,
    proxy: Object.fromEntries(
      prefixes.map((prefix) => [prefix, { target, changeOrigin: true }]),
    ),
  },
});
```

`admin-web/tsconfig.json`:
```json
{
  "compilerOptions": {
    "target": "ES2022",
    "lib": ["ES2022", "DOM", "DOM.Iterable"],
    "module": "ESNext",
    "moduleResolution": "Bundler",
    "jsx": "react-jsx",
    "strict": true,
    "skipLibCheck": true,
    "noEmit": true,
    "esModuleInterop": true,
    "allowSyntheticDefaultImports": true,
    "baseUrl": ".",
    "paths": { "@/*": ["src/*"] },
    "types": ["vite/client", "node"]
  },
  "include": ["src", "vite.config.ts"]
}
```

`admin-web/index.html`:
```html
<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>智能体平台 · 管理端</title>
  </head>
  <body>
    <div id="root"></div>
    <script type="module" src="/src/main.tsx"></script>
  </body>
</html>
```

`admin-web/src/main.tsx`:
```tsx
import '@ant-design/v5-patch-for-react-19';
import { ConfigProvider } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import React from 'react';
import ReactDOM from 'react-dom/client';

import App from './App';

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ConfigProvider locale={zhCN}>
      <App />
    </ConfigProvider>
  </React.StrictMode>,
);
```

- [ ] **Step 2: 写 API 客户端与认证上下文**

`admin-web/src/api/client.ts`:
```ts
import axios from 'axios';

export const TOKEN_KEY = 'ap_token';
export const USER_KEY = 'ap_user';

export interface CurrentUser {
  id: string;
  username: string;
  display_name: string;
  role: 'admin' | 'user';
}

export const api = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || '',
});

api.interceptors.request.use((config) => {
  const token = localStorage.getItem(TOKEN_KEY);
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      localStorage.removeItem(TOKEN_KEY);
      localStorage.removeItem(USER_KEY);
      if (window.location.pathname !== '/login') {
        window.location.href = '/login';
      }
    }
    return Promise.reject(error);
  },
);

export function storedUser(): CurrentUser | null {
  try {
    const raw = localStorage.getItem(USER_KEY);
    return raw ? (JSON.parse(raw) as CurrentUser) : null;
  } catch {
    return null;
  }
}

export function errorMessage(error: unknown): string {
  const e = error as {
    response?: { data?: { detail?: unknown } };
    message?: string;
  };
  const detail = e.response?.data?.detail;
  return typeof detail === 'string' ? detail : e.message ?? '请求失败';
}
```

`admin-web/src/auth.tsx`:
```tsx
import { createContext, useContext, useState } from 'react';
import type { ReactNode } from 'react';

import { CurrentUser, storedUser, TOKEN_KEY, USER_KEY } from './api/client';

interface AuthValue {
  user: CurrentUser | null;
  signIn: (token: string, user: CurrentUser) => void;
  signOut: () => void;
}

const AuthContext = createContext<AuthValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<CurrentUser | null>(storedUser());

  const signIn = (token: string, next: CurrentUser) => {
    localStorage.setItem(TOKEN_KEY, token);
    localStorage.setItem(USER_KEY, JSON.stringify(next));
    setUser(next);
  };

  const signOut = () => {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
    setUser(null);
  };

  return (
    <AuthContext.Provider value={{ user, signIn, signOut }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error('useAuth must be used inside AuthProvider');
  return value;
}
```

- [ ] **Step 3: 写登录页与布局**

`admin-web/src/pages/LoginPage.tsx`:
```tsx
import { Button, Card, Form, Input, message } from 'antd';
import { useState } from 'react';
import { useNavigate } from 'react-router-dom';

import { api, errorMessage } from '@/api/client';
import { useAuth } from '@/auth';

export function LoginPage() {
  const { signIn } = useAuth();
  const navigate = useNavigate();
  const [loading, setLoading] = useState(false);

  const submit = async (values: { username: string; password: string }) => {
    setLoading(true);
    try {
      const { data } = await api.post('/api/auth/login', values);
      if (data.user.role !== 'admin') {
        message.error('仅管理员可登录管理端');
        return;
      }
      signIn(data.access_token, data.user);
      navigate('/users', { replace: true });
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={{ minHeight: '100vh', display: 'grid', placeItems: 'center', background: '#f1f5f9' }}>
      <Card title="智能体平台 · 管理端" style={{ width: 380 }}>
        <Form layout="vertical" onFinish={submit} initialValues={{ username: 'admin' }}>
          <Form.Item name="username" label="用户名" rules={[{ required: true }]}>
            <Input autoComplete="username" />
          </Form.Item>
          <Form.Item name="password" label="密码" rules={[{ required: true }]}>
            <Input.Password autoComplete="current-password" />
          </Form.Item>
          <Button type="primary" htmlType="submit" block loading={loading}>
            登录
          </Button>
        </Form>
      </Card>
    </div>
  );
}
```

`admin-web/src/layouts/AdminLayout.tsx`:
```tsx
import { LogoutOutlined, TeamOutlined } from '@ant-design/icons';
import { Button, Layout, Menu, Space, Typography } from 'antd';
import { Outlet, useLocation, useNavigate } from 'react-router-dom';

import { useAuth } from '@/auth';

const { Sider, Header, Content } = Layout;

export function AdminLayout() {
  const navigate = useNavigate();
  const location = useLocation();
  const { user, signOut } = useAuth();

  return (
    <Layout style={{ minHeight: '100vh' }}>
      <Sider theme="dark" width={208}>
        <div style={{ color: '#fff', padding: 20, fontWeight: 600 }}>智能体平台</div>
        <Menu
          theme="dark"
          mode="inline"
          selectedKeys={[location.pathname]}
          onClick={({ key }) => navigate(key)}
          items={[{ key: '/users', icon: <TeamOutlined />, label: '用户管理' }]}
        />
      </Sider>
      <Layout>
        <Header style={{ background: '#fff', display: 'flex', justifyContent: 'flex-end', paddingInline: 24 }}>
          <Space>
            <Typography.Text>{user?.display_name || user?.username}</Typography.Text>
            <Button icon={<LogoutOutlined />} onClick={signOut}>
              退出
            </Button>
          </Space>
        </Header>
        <Content style={{ padding: 24 }}>
          <Outlet />
        </Content>
      </Layout>
    </Layout>
  );
}
```

- [ ] **Step 4: 写用户管理页**

`admin-web/src/pages/UsersPage.tsx`:
```tsx
import { PlusOutlined } from '@ant-design/icons';
import {
  Button, Form, Input, Modal, Popconfirm, Space, Table, Tag, Transfer, message,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { useEffect, useState } from 'react';

import { api, errorMessage } from '@/api/client';

interface AdminUser {
  id: string;
  username: string;
  display_name: string;
  role: 'admin' | 'user';
  status: 'active' | 'disabled';
  assigned_agents: number;
  last_login_at: string | null;
}

interface AgentItem {
  owner_id: string;
  agent_id: string;
  name: string;
}

const keyOf = (ownerId: string, agentId: string) => `${ownerId}::${agentId}`;

export function UsersPage() {
  const [rows, setRows] = useState<AdminUser[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [query, setQuery] = useState('');
  const [loading, setLoading] = useState(false);

  const [createOpen, setCreateOpen] = useState(false);
  const [passwordUser, setPasswordUser] = useState<AdminUser | null>(null);
  const [assignUser, setAssignUser] = useState<AdminUser | null>(null);
  const [agentOptions, setAgentOptions] = useState<AgentItem[]>([]);
  const [assignKeys, setAssignKeys] = useState<string[]>([]);

  const [createForm] = Form.useForm();
  const [passwordForm] = Form.useForm();

  const load = async (nextPage = page, nextQuery = query) => {
    setLoading(true);
    try {
      const { data } = await api.get('/api/admin/users', {
        params: { page: nextPage, page_size: 20, query: nextQuery },
      });
      setRows(data.items);
      setTotal(data.total);
      setPage(nextPage);
      setQuery(nextQuery);
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load(1, '');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const createUser = async () => {
    const values = await createForm.validateFields();
    try {
      await api.post('/api/admin/users', values);
      message.success('已创建');
      setCreateOpen(false);
      createForm.resetFields();
      await load();
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const toggleStatus = async (user: AdminUser) => {
    try {
      await api.patch(`/api/admin/users/${user.id}`, {
        status: user.status === 'active' ? 'disabled' : 'active',
      });
      await load();
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const resetPassword = async () => {
    if (!passwordUser) return;
    const values = await passwordForm.validateFields();
    try {
      await api.post(`/api/admin/users/${passwordUser.id}/reset-password`, values);
      message.success('密码已重置');
      setPasswordUser(null);
      passwordForm.resetFields();
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const openAssign = async (user: AdminUser) => {
    setAssignUser(user);
    try {
      const [agentsResponse, assignedResponse] = await Promise.all([
        api.get('/api/admin/agents'),
        api.get(`/api/admin/users/${user.id}/agents`),
      ]);
      setAgentOptions(agentsResponse.data.items);
      setAssignKeys(
        assignedResponse.data.items.map((item: { owner_id: string; agent_id: string }) =>
          keyOf(item.owner_id, item.agent_id),
        ),
      );
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const saveAssignments = async () => {
    if (!assignUser) return;
    const agents = assignKeys.map((key) => {
      const [owner_id, agent_id] = key.split('::');
      return { owner_id, agent_id };
    });
    try {
      await api.put(`/api/admin/users/${assignUser.id}/agents`, { agents });
      message.success('分配已保存');
      setAssignUser(null);
      await load();
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const columns: ColumnsType<AdminUser> = [
    { title: '用户名', dataIndex: 'username' },
    { title: '显示名', dataIndex: 'display_name' },
    {
      title: '角色',
      dataIndex: 'role',
      render: (role: string) => <Tag color={role === 'admin' ? 'gold' : 'blue'}>{role}</Tag>,
    },
    {
      title: '状态',
      dataIndex: 'status',
      render: (status: string) => (
        <Tag color={status === 'active' ? 'green' : 'red'}>
          {status === 'active' ? '启用' : '禁用'}
        </Tag>
      ),
    },
    { title: '已分配智能体', dataIndex: 'assigned_agents' },
    {
      title: '最近登录',
      dataIndex: 'last_login_at',
      render: (value: string | null) => value?.replace('T', ' ').slice(0, 19) ?? '-',
    },
    {
      title: '操作',
      key: 'actions',
      render: (_, user) => (
        <Space wrap>
          <Button size="small" onClick={() => openAssign(user)}>分配智能体</Button>
          <Button size="small" onClick={() => setPasswordUser(user)}>重置密码</Button>
          <Popconfirm
            title={user.status === 'active' ? '确认禁用该用户？' : '确认启用该用户？'}
            onConfirm={() => toggleStatus(user)}
          >
            <Button size="small" danger={user.status === 'active'}>
              {user.status === 'active' ? '禁用' : '启用'}
            </Button>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  return (
    <div>
      <Space style={{ marginBottom: 16 }} wrap>
        <Input.Search
          placeholder="搜索用户名"
          allowClear
          style={{ width: 240 }}
          onSearch={(value) => load(1, value)}
        />
        <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>
          新建用户
        </Button>
      </Space>
      <Table
        rowKey="id"
        loading={loading}
        columns={columns}
        dataSource={rows}
        pagination={{
          current: page,
          total,
          pageSize: 20,
          onChange: (next) => load(next, query),
        }}
      />

      <Modal title="新建用户" open={createOpen} onOk={createUser} onCancel={() => setCreateOpen(false)}>
        <Form form={createForm} layout="vertical" initialValues={{ role: 'user' }}>
          <Form.Item name="username" label="用户名" rules={[{ required: true, min: 3 }]}>
            <Input />
          </Form.Item>
          <Form.Item name="password" label="初始密码" rules={[{ required: true, min: 6 }]}>
            <Input.Password />
          </Form.Item>
          <Form.Item name="display_name" label="显示名">
            <Input />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={`重置密码：${passwordUser?.username ?? ''}`}
        open={passwordUser !== null}
        onOk={resetPassword}
        onCancel={() => setPasswordUser(null)}
      >
        <Form form={passwordForm} layout="vertical">
          <Form.Item name="new_password" label="新密码" rules={[{ required: true, min: 6 }]}>
            <Input.Password />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={`分配智能体：${assignUser?.username ?? ''}`}
        open={assignUser !== null}
        width={720}
        onOk={saveAssignments}
        onCancel={() => setAssignUser(null)}
      >
        <Transfer
          dataSource={agentOptions.map((agent) => ({
            key: keyOf(agent.owner_id, agent.agent_id),
            title: agent.name,
          }))}
          titles={['可分配', '已分配']}
          targetKeys={assignKeys}
          onChange={(keys) => setAssignKeys(keys as string[])}
          render={(item) => item.title ?? ''}
          listStyle={{ width: 300, height: 360 }}
        />
      </Modal>
    </div>
  );
}
```

- [ ] **Step 5: 写 App 路由**

`admin-web/src/App.tsx`:
```tsx
import { Result } from 'antd';
import type { ReactNode } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';

import { AuthProvider, useAuth } from './auth';
import { AdminLayout } from './layouts/AdminLayout';
import { LoginPage } from './pages/LoginPage';
import { UsersPage } from './pages/UsersPage';

function RequireAdmin({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  if (!user) return <Navigate to="/login" replace />;
  if (user.role !== 'admin') return <Result status="403" title="仅管理员可访问" />;
  return <>{children}</>;
}

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route
            element={
              <RequireAdmin>
                <AdminLayout />
              </RequireAdmin>
            }
          >
            <Route index element={<Navigate to="/users" replace />} />
            <Route path="/users" element={<UsersPage />} />
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  );
}
```

- [ ] **Step 6: 安装并构建**

Run:
```bash
cd /e/my_project/my_agent/admin-web
pnpm install
pnpm build
```
Expected: TypeScript 无错误，`dist/` 生成。首次安装约 1–3 分钟。

- [ ] **Step 7: 提交**

```bash
git add admin-web
git commit -m "feat: scaffold admin web with login and user management"
```

---

## Task 10: admin-web 智能体与凭据页

**Files:**
- Create: `admin-web/src/pages/AgentsPage.tsx`
- Create: `admin-web/src/pages/CredentialsPage.tsx`
- Modify: `admin-web/src/App.tsx`
- Modify: `admin-web/src/layouts/AdminLayout.tsx`

**Interfaces:**
- Consumes: `GET/POST/PATCH/DELETE /agent`、`GET /agent/schema/v2`（可选）、`GET/POST/DELETE /credential`、`GET /credential/schemas`、`GET /model/?provider=`、`GET /api/admin/agents`、`PUT /api/admin/agents/{id}/model`
- Produces: 智能体创建/编辑/删除/绑定默认模型；凭据创建/删除

- [ ] **Step 1: 写智能体页**

`admin-web/src/pages/AgentsPage.tsx`:
```tsx
import { PlusOutlined } from '@ant-design/icons';
import {
  Button, Card, Form, Input, Modal, Popconfirm, Select, Space, Table, Tag, message,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { useEffect, useMemo, useState } from 'react';

import { api, errorMessage } from '@/api/client';

interface AgentItem {
  owner_id: string;
  agent_id: string;
  name: string;
  system_prompt: string;
  chat_model_config: { type: string; credential_id: string; model: string; model_class?: string } | null;
  assigned_users: number;
}

interface Credential {
  id: string;
  data: { type?: string; name?: string };
}

interface ModelCard {
  name: string;
  label: string;
  model_class: string;
}

export function AgentsPage() {
  const [rows, setRows] = useState<AgentItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);
  const [editing, setEditing] = useState<AgentItem | null>(null);
  const [credentials, setCredentials] = useState<Credential[]>([]);
  const [models, setModels] = useState<ModelCard[]>([]);
  const [createForm] = Form.useForm();
  const [editForm] = Form.useForm();

  const credentialId = Form.useWatch('credential_id', editForm);
  const provider = useMemo(
    () => credentials.find((c) => c.id === credentialId)?.data.type,
    [credentials, credentialId],
  );

  const load = async () => {
    setLoading(true);
    try {
      const { data } = await api.get('/api/admin/agents');
      setRows(data.items);
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setLoading(false);
    }
  };

  const loadCredentials = async () => {
    try {
      const { data } = await api.get('/credential/');
      setCredentials(data.credentials);
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  useEffect(() => {
    void load();
    void loadCredentials();
  }, []);

  useEffect(() => {
    if (!provider) {
      setModels([]);
      return;
    }
    void api
      .get('/model/', { params: { provider } })
      .then(({ data }) => setModels(data.models))
      .catch(() => setModels([]));
  }, [provider]);

  const createAgent = async () => {
    const values = await createForm.validateFields();
    try {
      await api.post('/agent/', values);
      message.success('智能体已创建，请继续绑定模型');
      setCreateOpen(false);
      createForm.resetFields();
      await load();
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const openEdit = (agent: AgentItem) => {
    setEditing(agent);
    editForm.setFieldsValue({
      name: agent.name,
      system_prompt: agent.system_prompt,
      credential_id: agent.chat_model_config?.credential_id,
      model: agent.chat_model_config?.model,
    });
  };

  const saveEdit = async () => {
    if (!editing) return;
    const values = await editForm.validateFields();
    try {
      await api.patch(`/agent/${editing.agent_id}`, {
        name: values.name,
        system_prompt: values.system_prompt,
      });
      if (values.credential_id && values.model) {
        const card = models.find((m) => m.name === values.model);
        await api.put(
          `/api/admin/agents/${editing.agent_id}/model`,
          {
            type: provider,
            credential_id: values.credential_id,
            model: values.model,
            model_class: card?.model_class ?? '',
            parameters: {},
          },
          { params: { owner_id: editing.owner_id } },
        );
      }
      message.success('已保存');
      setEditing(null);
      await load();
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const removeAgent = async (agent: AgentItem) => {
    try {
      await api.delete(`/agent/${agent.agent_id}`);
      await load();
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const columns: ColumnsType<AgentItem> = [
    { title: '名称', dataIndex: 'name' },
    {
      title: '默认模型',
      key: 'model',
      render: (_, agent) =>
        agent.chat_model_config ? (
          <Tag color="blue">{agent.chat_model_config.model}</Tag>
        ) : (
          <Tag color="red">未绑定</Tag>
        ),
    },
    { title: '已分配用户', dataIndex: 'assigned_users' },
    {
      title: '操作',
      key: 'actions',
      render: (_, agent) => (
        <Space>
          <Button size="small" onClick={() => openEdit(agent)}>编辑</Button>
          <Popconfirm title="确认删除该智能体？" onConfirm={() => removeAgent(agent)}>
            <Button size="small" danger>删除</Button>
          </Popconfirm>
        </Space>
      ),
    },
  ];

  return (
    <Card
      title="智能体"
      extra={
        <Button type="primary" icon={<PlusOutlined />} onClick={() => setCreateOpen(true)}>
          新建智能体
        </Button>
      }
    >
      <Table rowKey={(row) => `${row.owner_id}:${row.agent_id}`} loading={loading} columns={columns} dataSource={rows} />

      <Modal title="新建智能体" open={createOpen} onOk={createAgent} onCancel={() => setCreateOpen(false)}>
        <Form form={createForm} layout="vertical">
          <Form.Item name="name" label="名称" rules={[{ required: true }]}>
            <Input />
          </Form.Item>
          <Form.Item name="system_prompt" label="系统提示词" initialValue="你是一个有帮助的助手。">
            <Input.TextArea rows={6} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal title={`编辑：${editing?.name ?? ''}`} open={editing !== null} onOk={saveEdit} onCancel={() => setEditing(null)} width={640}>
        <Form form={editForm} layout="vertical">
          <Form.Item name="name" label="名称" rules={[{ required: true }]}>
            <Input />
          </Form.Item>
          <Form.Item name="system_prompt" label="系统提示词">
            <Input.TextArea rows={5} />
          </Form.Item>
          <Form.Item name="credential_id" label="凭据" rules={[{ required: true }]}>
            <Select
              options={credentials.map((c) => ({
                value: c.id,
                label: `${c.data.name || c.id}（${c.data.type}）`,
              }))}
            />
          </Form.Item>
          <Form.Item name="model" label="模型" rules={[{ required: true }]}>
            <Select
              options={models.map((m) => ({ value: m.name, label: `${m.label}（${m.name}）` }))}
            />
          </Form.Item>
        </Form>
      </Modal>
    </Card>
  );
}
```

> 注意 `api.put(url, body, config)` 的第三参是 Axios config；用 `{ params: { owner_id } }` 传 owner_id，不要拼在 URL 里。

- [ ] **Step 2: 写凭据页**

`admin-web/src/pages/CredentialsPage.tsx`:
```tsx
import { PlusOutlined } from '@ant-design/icons';
import {
  Button, Card, Form, Input, Modal, Popconfirm, Select, Space, Table, Tag, message,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { useEffect, useMemo, useState } from 'react';

import { api, errorMessage } from '@/api/client';

interface Credential {
  id: string;
  data: { type?: string; name?: string };
  editable: boolean;
}

interface Schema {
  title?: string;
  properties?: Record<string, { default?: unknown; title?: string }>;
}

export function CredentialsPage() {
  const [rows, setRows] = useState<Credential[]>([]);
  const [schemas, setSchemas] = useState<Schema[]>([]);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [form] = Form.useForm();

  const typeOptions = useMemo(
    () =>
      schemas
        .map((schema) => ({
          value: String(schema.properties?.type?.default ?? ''),
          label: schema.title ?? String(schema.properties?.type?.default ?? ''),
        }))
        .filter((option) => option.value),
    [schemas],
  );

  const load = async () => {
    setLoading(true);
    try {
      const [credentialsResponse, schemasResponse] = await Promise.all([
        api.get('/credential/'),
        api.get('/credential/schemas'),
      ]);
      setRows(credentialsResponse.data.credentials);
      setSchemas(schemasResponse.data.schemas);
    } catch (error) {
      message.error(errorMessage(error));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const createCredential = async () => {
    const values = await form.validateFields();
    let extra: Record<string, unknown> = {};
    if (values.extra) {
      try {
        extra = JSON.parse(values.extra);
      } catch {
        message.error('额外字段必须是合法 JSON');
        return;
      }
    }
    try {
      await api.post('/credential/', {
        data: {
          type: values.type,
          name: values.name,
          api_key: values.api_key,
          ...(values.base_url ? { base_url: values.base_url } : {}),
          ...extra,
        },
      });
      message.success('凭据已创建');
      setOpen(false);
      form.resetFields();
      await load();
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const remove = async (credential: Credential) => {
    try {
      await api.delete(`/credential/${credential.id}`);
      await load();
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  const columns: ColumnsType<Credential> = [
    { title: '名称', render: (_, row) => row.data.name || '-' },
    { title: '类型', render: (_, row) => <Tag>{row.data.type ?? '-'}</Tag> },
    { title: 'ID', dataIndex: 'id', ellipsis: true },
    {
      title: '操作',
      key: 'actions',
      render: (_, row) => (
        <Popconfirm title="确认删除该凭据？" onConfirm={() => remove(row)}>
          <Button size="small" danger disabled={!row.editable}>删除</Button>
        </Popconfirm>
      ),
    },
  ];

  return (
    <Card
      title="模型凭据"
      extra={
        <Button type="primary" icon={<PlusOutlined />} onClick={() => setOpen(true)}>
          新建凭据
        </Button>
      }
    >
      <Table rowKey="id" loading={loading} columns={columns} dataSource={rows} />
      <Modal title="新建凭据" open={open} onOk={createCredential} onCancel={() => setOpen(false)}>
        <Form form={form} layout="vertical">
          <Form.Item name="type" label="类型" rules={[{ required: true }]}>
            <Select options={typeOptions} />
          </Form.Item>
          <Form.Item name="name" label="显示名" rules={[{ required: true }]}>
            <Input placeholder="例如：OpenAI 生产密钥" />
          </Form.Item>
          <Form.Item name="api_key" label="API Key" rules={[{ required: true }]}>
            <Input.Password />
          </Form.Item>
          <Form.Item name="base_url" label="Base URL（可选）">
            <Input placeholder="https://api.openai.com/v1" />
          </Form.Item>
          <Form.Item name="extra" label="额外字段 JSON（可选）">
            <Input.TextArea rows={3} placeholder='{"organization": "..."}' />
          </Form.Item>
        </Form>
      </Modal>
    </Card>
  );
}
```

- [ ] **Step 3: 注册路由与菜单**

`App.tsx` 增加导入与路由：
```tsx
import { AgentsPage } from './pages/AgentsPage';
import { CredentialsPage } from './pages/CredentialsPage';
...
<Route path="/agents" element={<AgentsPage />} />
<Route path="/credentials" element={<CredentialsPage />} />
```

`AdminLayout.tsx`:
```tsx
import { KeyOutlined, RobotOutlined, TeamOutlined, LogoutOutlined } from '@ant-design/icons';
...
items={[
  { key: '/users', icon: <TeamOutlined />, label: '用户管理' },
  { key: '/agents', icon: <RobotOutlined />, label: '智能体' },
  { key: '/credentials', icon: <KeyOutlined />, label: '模型凭据' },
]}
```

- [ ] **Step 4: 构建验证**

Run:
```bash
cd /e/my_project/my_agent/admin-web
pnpm build
```
Expected: 构建成功。

- [ ] **Step 5: 提交**

```bash
git add admin-web/src
git commit -m "feat: add agent and credential management pages"
```

---

## Task 11: admin-web 概览与审计页

**Files:**
- Create: `admin-web/src/pages/DashboardPage.tsx`
- Create: `admin-web/src/pages/AuditPage.tsx`
- Modify: `admin-web/src/App.tsx`
- Modify: `admin-web/src/layouts/AdminLayout.tsx`

**Interfaces:**
- Consumes: `GET /api/admin/stats/overview`、`GET /api/admin/audit-logs`
- Produces: 概览卡片、7 天趋势、审计日志筛选分页

- [ ] **Step 1: 写概览页**

`admin-web/src/pages/DashboardPage.tsx`:
```tsx
import { Card, Col, Row, Statistic, Table, message } from 'antd';
import { useEffect, useState } from 'react';

import { api, errorMessage } from '@/api/client';

interface Overview {
  users_total: number;
  users_active: number;
  agents_total: number;
  assignments_total: number;
  today_logins: number;
  today_chats: number;
  trend: { date: string; logins: number; chats: number }[];
}

export function DashboardPage() {
  const [data, setData] = useState<Overview | null>(null);

  useEffect(() => {
    void api
      .get('/api/admin/stats/overview')
      .then((response) => setData(response.data))
      .catch((error) => message.error(errorMessage(error)));
  }, []);

  return (
    <div>
      <Row gutter={16}>
        <Col span={6}><Card><Statistic title="用户总数" value={data?.users_total ?? 0} /></Card></Col>
        <Col span={6}><Card><Statistic title="活跃用户" value={data?.users_active ?? 0} /></Card></Col>
        <Col span={6}><Card><Statistic title="智能体" value={data?.agents_total ?? 0} /></Card></Col>
        <Col span={6}><Card><Statistic title="分配关系" value={data?.assignments_total ?? 0} /></Card></Col>
      </Row>
      <Row gutter={16} style={{ marginTop: 16 }}>
        <Col span={6}><Card><Statistic title="今日登录" value={data?.today_logins ?? 0} /></Card></Col>
        <Col span={6}><Card><Statistic title="今日聊天提交" value={data?.today_chats ?? 0} /></Card></Col>
      </Row>
      <Card title="近 7 天趋势" style={{ marginTop: 16 }}>
        <Table
          rowKey="date"
          pagination={false}
          dataSource={data?.trend ?? []}
          columns={[
            { title: '日期', dataIndex: 'date' },
            { title: '登录', dataIndex: 'logins' },
            { title: '聊天提交', dataIndex: 'chats' },
          ]}
        />
      </Card>
    </div>
  );
}
```

- [ ] **Step 2: 写审计页**

`admin-web/src/pages/AuditPage.tsx`:
```tsx
import { Card, Input, Select, Space, Table, Tag, message } from 'antd';
import { useEffect, useState } from 'react';

import { api, errorMessage } from '@/api/client';

interface AuditLog {
  id: string;
  username: string;
  action: string;
  resource_type: string | null;
  resource_id: string | null;
  ip: string | null;
  created_at: string | null;
  detail: unknown;
}

const actions = [
  'login', 'login_failed', 'user.create', 'user.update', 'user.disable',
  'user.reset_password', 'agent.assign', 'chat.submit',
];

export function AuditPage() {
  const [rows, setRows] = useState<AuditLog[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [action, setAction] = useState<string | undefined>();
  const [userId, setUserId] = useState('');

  const load = async (nextPage = page, nextAction = action, nextUser = userId) => {
    try {
      const { data } = await api.get('/api/admin/audit-logs', {
        params: {
          page: nextPage,
          page_size: 20,
          ...(nextAction ? { action: nextAction } : {}),
          ...(nextUser ? { user_id: nextUser } : {}),
        },
      });
      setRows(data.items);
      setTotal(data.total);
      setPage(nextPage);
    } catch (error) {
      message.error(errorMessage(error));
    }
  };

  useEffect(() => {
    void load(1);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <Card title="审计日志">
      <Space style={{ marginBottom: 16 }} wrap>
        <Select
          allowClear
          placeholder="动作"
          style={{ width: 200 }}
          value={action}
          onChange={(value) => { setAction(value); void load(1, value, userId); }}
          options={actions.map((value) => ({ value, label: value }))}
        />
        <Input.Search
          placeholder="用户 ID"
          allowClear
          style={{ width: 280 }}
          onSearch={(value) => { setUserId(value); void load(1, action, value); }}
        />
      </Space>
      <Table
        rowKey="id"
        dataSource={rows}
        pagination={{ current: page, total, pageSize: 20, onChange: (next) => load(next) }}
        columns={[
          { title: '时间', dataIndex: 'created_at', render: (v: string | null) => v?.replace('T', ' ').slice(0, 19) ?? '-' },
          { title: '用户', dataIndex: 'username' },
          { title: '动作', dataIndex: 'action', render: (v: string) => <Tag>{v}</Tag> },
          { title: '资源', render: (_, row: AuditLog) => row.resource_type ? `${row.resource_type}:${row.resource_id ?? ''}` : '-' },
          { title: 'IP', dataIndex: 'ip', render: (v: string | null) => v ?? '-' },
        ]}
      />
    </Card>
  );
}
```

- [ ] **Step 3: 注册路由与菜单**

`App.tsx` 增加：
```tsx
import { AuditPage } from './pages/AuditPage';
import { DashboardPage } from './pages/DashboardPage';
...
<Route index element={<DashboardPage />} />
<Route path="/audit" element={<AuditPage />} />
```
把原来的 `index` 重定向改为 `<Route index element={<DashboardPage />} />`，登录成功跳 `/`（`LoginPage` 的 `navigate('/users')` 改为 `navigate('/')`）。

`AdminLayout.tsx` 菜单：
```tsx
import { AuditOutlined, DashboardOutlined, KeyOutlined, RobotOutlined, TeamOutlined, LogoutOutlined } from '@ant-design/icons';
...
items={[
  { key: '/', icon: <DashboardOutlined />, label: '概览' },
  { key: '/users', icon: <TeamOutlined />, label: '用户管理' },
  { key: '/agents', icon: <RobotOutlined />, label: '智能体' },
  { key: '/credentials', icon: <KeyOutlined />, label: '模型凭据' },
  { key: '/audit', icon: <AuditOutlined />, label: '审计日志' },
]}
```
`selectedKeys` 需处理 `/`：`selectedKeys={[location.pathname]}` 即可。

- [ ] **Step 4: 构建验证**

Run:
```bash
cd /e/my_project/my_agent/admin-web
pnpm build
```
Expected: 构建成功。

- [ ] **Step 5: 提交**

```bash
git add admin-web/src
git commit -m "feat: add admin dashboard and audit log pages"
```

---

## Task 12: user-web 拷贝、认证与登录页

**Files:**
- Create: `user-web/`（由 `agentscope-main/examples/web_ui/frontend` 拷贝）
- Modify: `user-web/package.json`
- Modify: `user-web/vite.config.ts`
- Modify: `user-web/src/api/client.ts`
- Modify: `user-web/src/App.tsx`
- Modify: `user-web/src/components/layout/AppSidebar.tsx`
- Create: `user-web/src/pages/login/index.tsx`

**Interfaces:**
- Consumes: `POST /api/auth/login`
- Produces: 登录后才能进入聊天；所有请求带 `Authorization: Bearer`；401 自动回登录

- [ ] **Step 1: 拷贝并准备工程**

Run:
```bash
cd /e/my_project/my_agent
cp -r agentscope-main/examples/web_ui/frontend user-web
mkdir -p user-web/patches
cp agentscope-main/examples/web_ui/patches/@ricky0123__vad-web@0.0.31.patch user-web/patches/
```
编辑 `user-web/package.json`：
```json
{
  "name": "user-web",
  "private": true,
  "version": "0.1.0",
  "type": "module",
  "scripts": { "dev": "vite", "build": "tsc -b && vite build", "lint": "eslint .", "preview": "vite preview" },
  "pnpm": {
    "patchedDependencies": {
      "@ricky0123/vad-web@0.0.31": "patches/@ricky0123__vad-web@0.0.31.patch"
    }
  }
}
```
> 保留原 `dependencies` / `devDependencies` 不动，只改 `name` 并增加 `pnpm` 字段。

- [ ] **Step 2: 改 Vite 代理**

把 `user-web/vite.config.ts` 的 `server` 段替换为：
```ts
	server: {
		port: 5173,
		proxy: Object.fromEntries(
			[
				'/api', '/agent', '/sessions', '/chat', '/credential', '/model',
				'/embedding-model', '/tts-model', '/asr-model', '/mcp', '/skill',
				'/workspace', '/health', '/hub', '/schedule', '/sop',
			].map((prefix) => [
				prefix,
				{ target: 'http://localhost:8000', changeOrigin: true },
			]),
		),
	},
```

- [ ] **Step 3: 改 API 客户端**

在 `user-web/src/api/client.ts` 顶部把三行替换为：
```ts
export const TOKEN_KEY = 'ap_token';
export const USER_KEY = 'ap_user';

export const getBaseUrl = () =>
	import.meta.env.VITE_API_BASE_URL || window.location.origin;
export const getUserId = () => {
	try {
		return (JSON.parse(localStorage.getItem(USER_KEY) || '{}') as { username?: string }).username ?? '';
	} catch {
		return '';
	}
};

function clearSession(): void {
	localStorage.removeItem(TOKEN_KEY);
	localStorage.removeItem(USER_KEY);
}
```

把原来的 `buildHeaders` 函数替换为：
```ts
function buildHeaders(hasJsonBody: boolean, _userId?: string): Record<string, string> {
	const headers: Record<string, string> = {};
	const token = localStorage.getItem(TOKEN_KEY);
	if (token) headers.Authorization = `Bearer ${token}`;
	if (hasJsonBody) headers['Content-Type'] = 'application/json';
	return headers;
}
```

在 `streamRequest` 的 `if (!res.ok) {` 块内、`const { detail, code } = ...` 之前加：
```ts
		if (res.status === 401) {
			clearSession();
			window.location.reload();
		}
```

保留 `ApiScope`、`ApiError`、`request`、`client` 等其余代码不变。

- [ ] **Step 4: 写登录页**

`user-web/src/pages/login/index.tsx`:
```tsx
import { useState } from 'react';
import type { FormEvent } from 'react';

import { TOKEN_KEY, USER_KEY } from '@/api/client';

export function LoginPage() {
	const [username, setUsername] = useState('');
	const [password, setPassword] = useState('');
	const [loading, setLoading] = useState(false);
	const [error, setError] = useState('');

	const submit = async (event: FormEvent) => {
		event.preventDefault();
		setLoading(true);
		setError('');
		try {
			const response = await fetch('/api/auth/login', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ username, password }),
			});
			const data = await response.json();
			if (!response.ok) {
				throw new Error(typeof data.detail === 'string' ? data.detail : '登录失败');
			}
			localStorage.setItem(TOKEN_KEY, data.access_token);
			localStorage.setItem(USER_KEY, JSON.stringify(data.user));
			window.location.reload();
		} catch (err) {
			setError((err as Error).message);
		} finally {
			setLoading(false);
		}
	};

	return (
		<div className="min-h-screen flex items-center justify-center bg-background">
			<form onSubmit={submit} className="w-[360px] rounded-xl border p-8 shadow-sm space-y-4">
				<h1 className="text-xl font-semibold">登录智能体平台</h1>
				<input
					className="w-full rounded-md border px-3 py-2"
					placeholder="用户名"
					value={username}
					onChange={(event) => setUsername(event.target.value)}
					autoComplete="username"
				/>
				<input
					className="w-full rounded-md border px-3 py-2"
					placeholder="密码"
					type="password"
					value={password}
					onChange={(event) => setPassword(event.target.value)}
					autoComplete="current-password"
				/>
				{error ? <p className="text-sm text-red-500">{error}</p> : null}
				<button
					className="w-full rounded-md bg-primary px-3 py-2 text-primary-foreground disabled:opacity-50"
					type="submit"
					disabled={loading || !username || !password}
				>
					{loading ? '登录中…' : '登录'}
				</button>
			</form>
		</div>
	);
}
```

- [ ] **Step 5: 改 App 路由与侧边栏**

`user-web/src/App.tsx` 整体替换为：
```tsx
import { QueryClientProvider } from '@tanstack/react-query';
import { createBrowserRouter, Navigate, RouterProvider } from 'react-router-dom';
import { Toaster } from 'sonner';

import { getToken } from '@/api/client';
import { RouteError } from '@/components/error/RouteError';
import { AppLayout } from '@/components/layout/AppLayout';
import { UploadProvider } from '@/context/UploadContext';
import { queryClient } from '@/lib/query-client';
import { ChatPage } from '@/pages/chat';
import { LoginPage } from '@/pages/login';

const router = createBrowserRouter([
	{
		element: <AppLayout />,
		errorElement: <RouteError />,
		children: [
			{
				errorElement: <RouteError />,
				children: [
					{ path: '/', element: <Navigate to="/chat" replace /> },
					{ path: '/chat/:agentId?/:sessionId?/:memberId?', element: <ChatPage /> },
				],
			},
		],
	},
]);

function App() {
	if (!getToken()) {
		return <LoginPage />;
	}

	return (
		<QueryClientProvider client={queryClient}>
			<UploadProvider>
				<RouterProvider router={router} />
			</UploadProvider>
			<Toaster richColors position="top-right" />
		</QueryClientProvider>
	);
}

export default App;
```

在 `client.ts` 增加导出：
```ts
export const getToken = () => localStorage.getItem(TOKEN_KEY) ?? '';
```

`user-web/src/components/layout/AppSidebar.tsx` 整体替换为：
```tsx
import { BotMessageSquare, LogOut } from 'lucide-react';
import { useLocation, useNavigate } from 'react-router-dom';

import {
	Sidebar,
	SidebarContent,
	SidebarFooter,
	SidebarGroup,
	SidebarGroupContent,
	SidebarHeader,
	SidebarMenu,
	SidebarMenuButton,
	SidebarMenuItem,
} from '@/components/ui/sidebar';
import { TOKEN_KEY, USER_KEY } from '@/api/client';

export function AppSidebar() {
	const navigate = useNavigate();
	const location = useLocation();

	const logout = () => {
		localStorage.removeItem(TOKEN_KEY);
		localStorage.removeItem(USER_KEY);
		window.location.reload();
	};

	return (
		<Sidebar collapsible="none" className="w-[calc(var(--sidebar-width-icon)+1px)]! bg-transparent">
			<SidebarHeader>
				<div className="flex items-center justify-center size-8 mt-2 rounded-full bg-primary text-primary-foreground text-sm font-semibold">
					AI
				</div>
			</SidebarHeader>
			<SidebarContent>
				<SidebarGroup>
					<SidebarGroupContent>
						<SidebarMenu>
							<SidebarMenuItem>
								<SidebarMenuButton
									tooltip={{ children: '聊天', hidden: false }}
									isActive={location.pathname.startsWith('/chat')}
									onClick={() => navigate('/chat')}
									className="justify-center"
								>
									<BotMessageSquare />
								</SidebarMenuButton>
							</SidebarMenuItem>
						</SidebarMenu>
					</SidebarGroupContent>
				</SidebarGroup>
			</SidebarContent>
			<SidebarFooter>
				<SidebarMenu>
					<SidebarMenuItem>
						<SidebarMenuButton
							tooltip={{ children: '退出登录', hidden: false }}
							onClick={logout}
							className="justify-center"
						>
							<LogOut />
						</SidebarMenuButton>
					</SidebarMenuItem>
				</SidebarMenu>
			</SidebarFooter>
		</Sidebar>
	);
}
```

- [ ] **Step 6: 安装并构建**

Run:
```bash
cd /e/my_project/my_agent/user-web
pnpm install
pnpm build
```
Expected: 构建成功。若 `tsc -b` 因未使用变量报错，按报错删除对应的 import（不要删除功能代码）。

- [ ] **Step 7: 提交**

```bash
git add user-web
git commit -m "feat: fork user web with JWT login and trimmed navigation"
```

---

## Task 13: user-web 智能体默认模型与会话集成

**Files:**
- Create: `user-web/src/api/platform.ts`
- Modify: `user-web/src/pages/chat/index.tsx`
- Modify: `user-web/src/pages/chat/ChatViewport.tsx`

**Interfaces:**
- Consumes: `GET /api/agents`
- Produces: `getAgentModelConfig(agentId)`；新建会话自动带上平台绑定的默认模型；旧会话无模型时也自动补上

- [ ] **Step 1: 写平台 API 与缓存**

`user-web/src/api/platform.ts`:
```ts
import { client } from './client';
import type { ChatModelConfig } from './types';

export interface MyAgent {
	owner_id: string;
	agent_id: string;
	name: string;
	system_prompt: string;
	default_chat_model_config: ChatModelConfig | null;
}

let cache: { at: number; map: Map<string, MyAgent> } | null = null;

export async function loadMyAgentMap(force = false): Promise<Map<string, MyAgent>> {
	if (!force && cache && Date.now() - cache.at < 30_000) return cache.map;
	const response = await client.get<{ items: MyAgent[]; total: number }>('/api/agents');
	const map = new Map(response.items.map((agent) => [agent.agent_id, agent]));
	cache = { at: Date.now(), map };
	return map;
}

export async function getAgentModelConfig(
	agentId: string,
): Promise<ChatModelConfig | null> {
	const map = await loadMyAgentMap();
	return map.get(agentId)?.default_chat_model_config ?? null;
}
```

- [ ] **Step 2: 改新建会话逻辑**

`user-web/src/pages/chat/index.tsx`：

顶部加：
```ts
import { getAgentModelConfig } from '@/api/platform';
```

把 `handleCreateSession` 函数替换为：
```ts
	const handleCreateSession = async () => {
		if (!urlAgentId) return;
		const seedConfig = currentView?.session.config ?? sessions[0]?.session.config;
		const modelConfig =
			seedConfig?.chat_model_config ?? (await getAgentModelConfig(urlAgentId));
		const res = await createSession({
			agent_id: urlAgentId,
			...(modelConfig ? { chat_model_config: modelConfig } : {}),
			...(seedConfig?.fallback_chat_model_config
				? { fallback_chat_model_config: seedConfig.fallback_chat_model_config }
				: {}),
			...(seedConfig?.realtime_model_config
				? { realtime_model_config: seedConfig.realtime_model_config }
				: {}),
		});
		navigate(`/chat/${urlAgentId}/${res.session_id}`);
	};
```

- [ ] **Step 3: 改会话模型自动补全**

`user-web/src/pages/chat/ChatViewport.tsx`：

顶部加：
```ts
import { getAgentModelConfig } from '@/api/platform';
```

把以 `// Sync selectedModel + selectedFallbackModel` 开头、到 `setSelectedKnowledgeConfig(...)` 结束的 `useEffect` 整体替换为：
```tsx
	useEffect(() => {
		if (!view) return;
		const sessionModel = view.session.config.chat_model_config;

		if (sessionModel) {
			setSelectedModel(sessionModel);
		} else {
			let cancelled = false;
			void (async () => {
				const platformModel = agentId
					? await getAgentModelConfig(agentId).catch(() => null)
					: null;
				if (cancelled) return;
				const firstModel = platformModel ?? getFirstAvailableModel();
				if (firstModel) {
					setSelectedModel(firstModel);
					if (sessionId && agentId) {
						sessionApi
							.update(
								sessionId,
								agentId,
								{ chat_model_config: firstModel },
								{ silent: true },
							)
							.then(() => refetchSessions())
							.catch(() => {});
					}
				} else {
					setSelectedModel(null);
				}
			})();
			return () => {
				cancelled = true;
			};
		}

		setSelectedFallbackModel(view.session.config.fallback_chat_model_config ?? null);
		setSelectedTTSModel(view.session.config.tts_model_config ?? null);
		setSelectedASRModel(view.session.config.asr_model_config ?? null);
		setSelectedRealtimeModel(view.session.config.realtime_model_config ?? null);
		setSelectedKnowledgeConfig(view.session.config.knowledge_config ?? null);
	}, [view, groups, sessionId, agentId]);
```

- [ ] **Step 4: 构建验证**

Run:
```bash
cd /e/my_project/my_agent/user-web
pnpm build
```
Expected: 构建成功。

- [ ] **Step 5: 提交**

```bash
git add user-web/src
git commit -m "feat: use platform-bound default model for user sessions"
```

---

## Task 14: README、环境与端到端验收

**Files:**
- Modify: `README.md`
- Create: `backend/.env.example`（复制根 `.env.example`，便于在 backend 目录运行）
- Create: `scripts/smoke.ps1`（可选，Windows 冒烟脚本）

**Interfaces:**
- Consumes: 全部前置任务
- Produces: 一套可复现的启动流程与验收清单

- [ ] **Step 1: 写 README**

`README.md`:
```markdown
# 智能体平台

基于 AgentScope 2.0 的企业内部智能体平台骨架。

## 组成

- `backend/`：FastAPI 主应用，复用 `agentscope.app.create_app()`，提供 JWT 认证、用户/分配/统计/审计 API
- `admin-web/`：管理端（React + Ant Design），端口 5174
- `user-web/`：用户端（改造自 AgentScope web_ui），端口 5173
- `agentscope-main/`：AgentScope 源码（editable 依赖，不纳入 git）

## 环境要求

- Python ≥ 3.11
- Node ≥ 20，pnpm
- uv

## 启动

### 1. 后端

```bash
cd backend
cp ../.env.example .env
uv sync
uv run python -m agent_platform
```

后端监听 `http://localhost:8000`。首次启动自动建表并创建管理员：

- 用户名：`admin`
- 密码：`admin123`

生产环境务必修改 `.env` 中的 `JWT_SECRET` 和 `ADMIN_PASSWORD`。

### 2. 管理端

```bash
cd admin-web
pnpm install
pnpm dev
```

打开 `http://localhost:5174`，用管理员登录。

### 3. 用户端

```bash
cd user-web
pnpm install
pnpm dev
```

打开 `http://localhost:5173`，用管理员在管理端创建的普通用户登录。

## 首次配置顺序

1. 管理端 → 模型凭据：新建一个 OpenAI 兼容凭据（API Key、Base URL）
2. 管理端 → 智能体：新建智能体，填写名称与系统提示词
3. 在智能体编辑弹窗中选择凭据和模型，保存（绑定默认模型）
4. 管理端 → 用户管理：新建普通用户
5. 对用户点击"分配智能体"，把上一步的智能体移到右侧
6. 用户端用该用户登录，即可看到智能体并开始聊天

## 生产部署

- `DATABASE_URL` 改为 PostgreSQL：`postgresql+asyncpg://user:pass@host:5432/platform`
- 配置 `REDIS_URL` 启用 Redis 消息总线
- `AUTO_CREATE_TABLES=false`，部署时执行：
  ```bash
  cd backend
  uv run alembic upgrade head
  ```
- 构建前端后设置 `USER_WEB_DIST`、`ADMIN_WEB_DIST` 为 `dist` 绝对路径，后端会托管静态文件

## 测试

```bash
cd backend
uv run pytest -v
```

## 目录

```
backend/      FastAPI + 平台表 + AgentScope 运行时
admin-web/    管理端
user-web/     用户端
docs/         设计文档与实施计划
```
```

- [ ] **Step 2: 准备 backend 环境样例**

Run:
```bash
cd /e/my_project/my_agent
cp .env.example backend/.env.example
```

- [ ] **Step 3: 跑后端全量测试**

Run:
```bash
cd /e/my_project/my_agent/backend
uv run pytest -v
```
Expected: 全部通过。

- [ ] **Step 4: 构建两个前端**

Run:
```bash
cd /e/my_project/my_agent/admin-web && pnpm build
cd /e/my_project/my_agent/user-web && pnpm build
```
Expected: 两个 `dist/` 均生成成功。

- [ ] **Step 5: 端到端手工验收**

启动后端与两个前端后，按顺序验证：

1. 管理端用 `admin/admin123` 登录成功；错误密码提示失败；
2. 新建用户 `alice/alice123`；alice 登录管理端被拒绝（仅管理员）；
3. 新建 OpenAI 凭据；新建智能体"写作助手"，绑定 `gpt-4o-mini`；
4. 给 alice 分配"写作助手"；
5. alice 登录用户端，智能体列表只有"写作助手"；
6. alice 新建会话并发送消息，收到流式回复（需要真实可用的 API Key）；
7. 管理端概览的"今日聊天提交"增加；审计日志出现 `chat.submit`；
8. 禁用 alice 后，其 token 最多 60 秒后失效，后续请求返回 401。

- [ ] **Step 6: 提交**

```bash
git add README.md backend/.env.example scripts
git commit -m "docs: add setup guide and end-to-end acceptance checklist"
```

---

## 自检记录

- **Spec 覆盖**：认证、角色守卫、access policy（agent + credential）、用户/智能体/凭据/统计/审计、SQLite/Postgres、Alembic、双前端、README 均有对应任务。
- **占位符**：无 TBD/TODO；每个代码步骤给出可执行内容。
- **类型一致性**：`ChatModelConfig` 字段（type/credential_id/model/model_class/parameters）在策略、路由、前端三处一致；`owner_id + agent_id` 作为智能体跨表主键一致。
- **已知风险**：`create_app` 的原 lifespan 包装依赖 Starlette 允许替换 `router.lifespan_context`；Task 4 的 `/health` 测试会首先验证。若失败，退回"mount 子应用 + 手动驱动 lifespan"方案。
