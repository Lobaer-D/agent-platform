# 智能体平台设计文档（基于 AgentScope 2.0）

- 日期：2026-12-03
- 状态：待评审
- 范围：v1 可运行的平台骨架（管理端、用户端、后端、数据库）
- 依赖源码：`agentscope-main/`（AgentScope 2.0.13dev，Apache-2.0）

## 1. 背景与目标

基于 AgentScope 搭建一个企业内部智能体平台：

- **管理员**创建账号、配置模型与密钥、创建并发布智能体、把智能体分配给指定用户；
- **普通用户**登录后只能看到被授权的智能体，进行流式对话并管理自己的会话历史；
- 平台记录登录、管理操作和聊天用量，供管理员审计与查看运营概览。

AgentScope 2.0 已提供 `agentscope.app.create_app()`：一个 FastAPI 服务，内含多用户/多会话、流式对话、权限审批、知识库、MCP、定时任务等能力。本平台**不重写智能体运行时**，而是复用该服务并按企业内部场景补上"账号体系 + 管理员/用户角色 + 智能体发布分配 + 管理端"。

### 1.1 v1 验收标准

1. 管理员可用初始账号登录管理端，创建/禁用普通用户并分配智能体；
2. 普通用户登录用户端，只能看到分配给自己的智能体；
3. 用户选择智能体后能创建会话、收发流式消息、查看/重命名/删除历史会话；
4. 管理员可创建智能体、配置模型/密钥、编辑系统提示词，并查看分配情况；
5. 管理端有运营概览（用户数、智能体数、今日请求/活跃用户）与审计日志；
6. 全新环境按 README 一条命令启动后端、两个前端，无需手工建表。

## 2. 范围

### 2.1 v1 包含

- 企业内账号体系：管理员开户，不开放自助注册
- JWT 认证、admin / user 角色
- 智能体配置（名称、描述、系统提示词、模型等核心字段）、发布、按用户分配
- 模型与凭据管理（复用 AgentScope 接口）
- 用户端：登录、智能体列表、会话历史、流式聊天
- 管理端：登录、用户管理、智能体管理、模型/密钥、运营概览、审计日志
- SQLite（开发）/ PostgreSQL（生产）双支持
- 审计日志与基础运营统计

### 2.2 v1 不包含（YAGNI）

- 自助注册、邀请码、第三方登录、SSO/LDAP
- 计费、配额、按租户隔离（平台为单企业多用户）
- 用户端文件上传、知识库问答、定时任务、渠道接入（钉钉/飞书等）、语音/实时通话、SOP
- 多进程横向扩展与高可用部署（代码保留 Redis 切换能力）
- 智能体市场、用户自建智能体

被裁掉的能力在 AgentScope 后端仍存在，只是 UI 不暴露，后续可逐项打开。

## 3. 总体架构

```
┌──────────────────┐        ┌──────────────────┐
│   admin-web      │        │    user-web      │
│ React+Vite+AntD  │        │ React+Vite+shadcn│
│ dev :5174        │        │ dev :5173        │
└────────┬─────────┘        └────────┬─────────┘
         │ JWT                       │ JWT
         └─────────────┬─────────────┘
                       ▼
┌────────────────────────────────────────────────────────┐
│ backend（FastAPI，单进程，:8000）                       │
│                                                        │
│  CORSMiddleware（最外层）                                │
│  AuthMiddleware：JWT → 注入 X-User-ID                   │
│  RoleGuard：/agent、/credential、/model 写操作仅 admin   │
│                                                        │
│  平台路由                                               │
│    /api/auth/*        登录 / 当前用户 / 改密             │
│    /api/admin/*       用户、分配、统计、审计              │
│  AgentScope 原生路由（create_app 提供）                  │
│    /agent /sessions /chat /credential /model ...        │
│  静态托管（可选）：/admin → admin-web/dist，/ → user-web  │
│                                                        │
│  AsyncSQLAlchemyStorage + LocalWorkspaceManager        │
│  + EnterpriseAccessPolicy                              │
└───────────────────┬────────────────────────────────────┘
                    ▼
     SQLite（开发）/ PostgreSQL（生产）
     可选 Redis（消息总线，生产）
```

### 3.1 关键决策

**D1：`create_app()` 返回的 app 作为根应用，平台路由直接注册进去，不 mount 子应用。**

原因：Starlette 的 `Mount` 不会执行子应用的 lifespan，AgentScope 的 `ChatService`、`SessionService`、消息总线等都在 lifespan 中初始化，mount 会导致运行时缺服务。`create_app()` 本身支持追加路由和 `extra_middlewares`，直接当根应用最稳。

**D2：身份转换为 `X-User-ID` 请求头，而不是改 AgentScope 源码。**

AgentScope 路由统一通过 `deps.get_current_user_id` 读取 `X-User-ID`（源码注释明确说是临时身份方案）。平台用纯 ASGI 中间件完成 "JWT → user_id → header"，AgentScope 全部路由零改动；后续官方换 JWT 时只需替换中间件。

**D3：智能体属主是管理员，普通用户通过 access policy 获得只读使用权。**

AgentScope 默认资源按属主隔离（`DenyAllResourceAccessPolicy`），但提供 `ResourceAccessPolicyBase` 扩展点。平台实现 `EnterpriseAccessPolicy`，按分配表返回管理员名下 agent 的 READ 引用，并按"被分配智能体的默认模型"返回对应 credential 的 READ 引用（聊天运行时以普通用户身份解析凭据，不共享会失败）。凭据明文始终不返回给用户端，用户只能间接使用。

**D4：管理端和用户端是两个独立前端。**

用户端基于官方 `examples/web_ui` 拷贝改造，保留成熟聊天体验；管理端另建 React + Ant Design，表单/表格开发效率高。两者独立构建、独立部署。

## 4. 后端设计

### 4.1 技术栈

| 类别 | 选型 |
| --- | --- |
| 语言 | Python ≥ 3.11 |
| Web | FastAPI + uvicorn |
| 智能体运行时 | AgentScope 2.0（`agentscope-main`，editable 安装） |
| 存储 | `AsyncSQLAlchemyStorage`（SQLAlchemy 2.0 async） |
| 驱动 | 开发 `aiosqlite`；生产 `asyncpg` |
| 迁移 | Alembic（只管理 `platform_*` 表） |
| 认证 | PyJWT（HS256）+ passlib[bcrypt] |
| 配置 | pydantic-settings + `.env` |
| 包管理 | uv（后端），pnpm（前端） |

### 4.2 目录结构

```
backend/
├── pyproject.toml               # agentscope 通过 tool.uv.sources 指向 ../agentscope-main
├── alembic.ini
├── alembic/                     # 平台表迁移（生产）
└── src/agent_platform/
    ├── __init__.py
    ├── __main__.py              # python -m agent_platform
    ├── main.py                  # 组装根应用、合并 lifespan、注册路由与静态资源
    ├── config.py                # Settings（环境变量）
    ├── db.py                    # 平台自己的 async engine / session factory
    ├── models.py                # platform_users / platform_agent_assignments / platform_audit_logs
    ├── auth.py                  # 密码哈希、JWT 签发校验、require_user / require_admin
    ├── middleware.py            # AuthMiddleware（纯 ASGI）、RoleGuard
    ├── access_policy.py         # EnterpriseAccessPolicy
    ├── runtime.py               # 构造 create_app() 所需组件
    ├── seed.py                  # 首次启动创建管理员
    ├── audit.py                 # 审计写入辅助
    └── routers/
        ├── auth.py
        ├── admin_users.py
        ├── admin_agents.py
        └── admin_stats.py
```

### 4.3 应用组装与启动顺序

`main.py` 的 `build_app()`：

1. 读取 `Settings`；
2. 构造 `AsyncSQLAlchemyStorage(database_url, create_tables=True)`；
3. 构造消息总线：有 `REDIS_URL` 用 `RedisMessageBus`，否则 `InMemoryMessageBus`；
4. 构造 `LocalWorkspaceManager(basedir=WORKSPACE_DIR)`；
5. 调用 `create_app(...)`，关键参数：
   ```python
   create_app(
       storage=storage,
       message_bus=bus,
       workspace_manager=workspace_manager,
       resource_access_policy=EnterpriseAccessPolicy(session_factory),
       extra_middlewares=[
           Middleware(cls=AuditMiddleware, kwargs={...}),
           Middleware(cls=AuthMiddleware, kwargs={...}),
           Middleware(
               cls=CORSMiddleware,
               kwargs={
                   "allow_origins": settings.cors_origins,
                   "allow_methods": ["*"],
                   "allow_headers": ["*"],
                   "allow_credentials": True,
               },
           ),
       ],
       enable_scheduler=False,
       enable_channel_worker=False,
       title="Agent Platform",
   )
   ```
6. 用组合 lifespan 包住 create_app 的 lifespan：进入原 lifespan 后，执行 `init_platform_schema()`（`AUTO_CREATE_TABLES=true` 时 `create_all`）与 `seed_admin()`；
7. `app.include_router()` 注册平台路由；
8. 若前端构建产物存在，挂载静态目录（`/admin` → admin-web，`/` → user-web，SPA fallback）。

> 顺序注意：`app.add_middleware` 是前插。`extra_middlewares` 按 `[AuditMiddleware, AuthMiddleware, CORSMiddleware]` 传入，实际请求链路为 CORS → Auth → Audit → 业务路由：CORS 在最外层，OPTIONS 预检不经过鉴权；Auth 先注入用户身份，Audit 随后能读到身份并观察响应状态码。

### 4.4 身份认证

- 登录：`POST /api/auth/login`，校验 bcrypt 哈希与 `status=active`，签发 JWT；
- JWT claims：`sub`（用户 ID）、`username`、`role`、`exp`（默认 7 天）；
- 传输：`Authorization: Bearer <token>`；WebSocket 允许 `?token=`；
- `AuthMiddleware`（纯 ASGI，不缓冲响应体，兼容流式/WebSocket）：
  - 公开路径：`/health`、`/api/auth/login`、`/docs`、`/openapi.json`、静态资源、`OPTIONS`；
  - 解析并校验 token；失败时 HTTP 返回 401 JSON，WebSocket 以 4401 关闭；
  - 先删除客户端传入的所有 `x-user-id`，再写入服务端解析出的用户 ID（防止伪造），并写入 `scope["state"]["user"]`；
  - 用户状态/角色带 60 秒进程内缓存，禁用用户最多 60 秒后失效（缓存 miss 时查库）。
- 角色守卫：`POST/PUT/PATCH/DELETE` 命中 `/agent`、`/credential`、`/model`、`/embedding-model`、`/tts-model`、`/asr-model`、`/mcp`、`/skill` 前缀时要求 `role=admin`，否则 403。`/api/admin/*` 全部要求 admin。

### 4.5 权限与智能体发布

- 管理员创建智能体时，AgentScope 记录的属主是管理员自己的 `user_id`；
- 管理员在管理端勾选用户 → 写入 `platform_agent_assignments`；
- **默认模型绑定**：AgentScope 的 `ChatModelConfig` 是会话级配置（建会话时由客户端传入），AgentData 本身不含模型。平台新增 `platform_agent_settings(owner_id, agent_id, chat_model_config JSON)`，管理员发布智能体时同时指定默认模型（provider、credential_id、model、model_class、parameters）；
- `EnterpriseAccessPolicy.list_accessible(viewer_id, AGENT)`：查询分配表，返回
  `ResourceRef(kind=AGENT, owner_id=<管理员的 user_id>, resource_id=<agent_id>, permission=READ)`；
- `EnterpriseAccessPolicy.list_accessible(viewer_id, CREDENTIAL)`：查询"被分配智能体 → 其默认模型引用的 credential_id"，返回管理员名下这些凭据的 READ 引用。原因：聊天运行时 `ChatService` 用**会话属主（普通用户）**调用 `resolve_credential`，不共享会在聊天启动时报 404；凭据值仍由 AgentScope 掩码，用户只能使用、不能读取明文；
- 查询 `KNOWLEDGE_BASE` 默认返回空（v1 不共享）；
- 用户端智能体列表走平台接口 `GET /api/agents`（返回 agent 基本信息 + 默认 `chat_model_config`），不直接暴露管理员的全部 `/agent/`；
- 用户建会话：`POST /sessions/` 带 `agent_id` 和平台下发的 `chat_model_config`；路由内部调用 `access.resolve_agent` 与 `_validate_session_config`，两者都能通过策略解析；
- 用户不能编辑/删除被分配的智能体（策略只给 READ）。

### 4.6 平台数据模型

所有平台表以 `platform_` 前缀命名，与 AgentScope 表共存同一数据库。AgentScope 通过 `create_all` 管理自己的表；平台表由 Alembic 管理（开发环境可自动 `create_all`）。

**platform_users**

| 列 | 类型 | 说明 |
| --- | --- | --- |
| id | String(32) PK | uuid4 hex |
| username | String(64) unique | 登录名 |
| password_hash | String(255) | bcrypt |
| display_name | String(64) | 显示名 |
| role | String(16) | `admin` / `user` |
| status | String(16) | `active` / `disabled` |
| last_login_at | DateTime nullable | |
| created_at / updated_at | DateTime | |

**platform_agent_assignments**

| 列 | 类型 | 说明 |
| --- | --- | --- |
| id | String(32) PK | |
| user_id | String(32) FK platform_users.id | 被分配用户 |
| owner_id | String(255) | agent 属主（管理员 user_id） |
| agent_id | String(255) | AgentScope agent id |
| created_at | DateTime | |
| 约束 | Unique(user_id, owner_id, agent_id) | |

**platform_agent_settings**

| 列 | 类型 | 说明 |
| --- | --- | --- |
| owner_id | String(255) PK 之一 | agent 属主（管理员 user_id） |
| agent_id | String(255) PK 之一 | AgentScope agent id |
| chat_model_config | JSON | `ChatModelConfig`：type / credential_id / model / model_class / parameters |
| updated_at | DateTime | |
| 约束 | PK(owner_id, agent_id) | |

**platform_audit_logs**

| 列 | 类型 | 说明 |
| --- | --- | --- |
| id | String(32) PK | |
| user_id | String(32) nullable | 失败登录时为空 |
| username_snapshot | String(64) | 当时用户名 |
| action | String(64) | login / login_failed / user.create / user.disable / agent.assign / agent.unassign / agent.create / agent.update / agent.delete / chat.submit |
| resource_type | String(32) nullable | user / agent / credential ... |
| resource_id | String(255) nullable | |
| detail | JSON nullable | 附加信息 |
| ip | String(64) nullable | |
| created_at | DateTime indexed | |

### 4.7 API 契约

统一响应：成功直接返回业务 JSON；错误返回 `{"detail": "..."}`（沿用 FastAPI 约定）。分页统一 `page`（从 1 开始）、`page_size`（默认 20，最大 100），返回 `{"items": [...], "total": n, "page": p, "page_size": s}`。

**认证**

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/auth/login` | `{username, password}` → `{access_token, token_type:"bearer", user}` |
| GET | `/api/auth/me` | 当前用户信息 |
| POST | `/api/auth/password` | `{old_password, new_password}` |

**用户管理（admin）**

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/admin/users?query=&page=&page_size=` | 用户列表，含分配数量 |
| POST | `/api/admin/users` | `{username, password, display_name, role}` |
| PATCH | `/api/admin/users/{id}` | `{display_name?, status?, role?}` |
| POST | `/api/admin/users/{id}/reset-password` | `{new_password}` |
| GET | `/api/admin/users/{id}/agents` | 已分配 agent 列表 |
| PUT | `/api/admin/users/{id}/agents` | `{agents:[{owner_id, agent_id}]}` 全量替换分配 |

**智能体管理**

- 智能体 CRUD 直接使用 AgentScope 原生接口（管理端带 admin JWT 调用）：
  `GET/POST /agent/`、`PATCH/DELETE /agent/{id}`、`GET /agent/schema/v2`；
- 模型/凭据直接使用 `/model`、`/credential` 原生接口；创建智能体前需先配置模型（及必要凭据），管理端按"模型/密钥 → 智能体 → 分配用户"的顺序引导；
- 平台补充：
  | 方法 | 路径 | 说明 |
  | --- | --- | --- |
  | GET | `/api/admin/agents` | 聚合所有 admin 用户名下智能体（遍历 role=admin，调用 `storage.list_agents`），返回 owner_id + 默认模型 + 已分配用户数 |
  | PUT | `/api/admin/agents/{agent_id}/model?owner_id=` | 设置默认模型 `{type, credential_id, model, model_class?, parameters?}` |
  | GET | `/api/admin/agents/{agent_id}/assignments?owner_id=` | 分配用户明细 |
- v1 允许多个 admin 账号，但智能体归属创建者；`/agent/` 原生列表只显示当前管理员自己的，平台聚合列表负责跨管理员展示，避免"看不到别人创建的智能体"。

**用户侧（需登录，任意角色）**

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/agents` | 当前用户被分配的智能体：owner_id、agent_id、name、system_prompt、default_chat_model_config |
| GET | `/api/agents/{agent_id}` | 单个被分配智能体详情（含默认模型） |

用户侧只返回被分配的智能体；聊天、会话仍走 AgentScope 原生 `/sessions/`、`/chat/`、`/sessions/{id}/stream`。

**运营与审计（admin）**

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/admin/stats/overview` | 总用户数、活跃用户数、智能体数、今日登录/聊天请求数、近 7 天趋势 |
| GET | `/api/admin/audit-logs?user_id=&action=&from=&to=&page=&page_size=` | 审计日志倒序分页 |

### 4.8 审计与统计

- 平台自己的路由通过 `audit.record(session, ...)` 随业务事务落库；
- 走 AgentScope 原生路由的操作（智能体/模型/凭据 CRUD、聊天提交）由 `AuditMiddleware` 统一记录：
  - 中间件只包装 ASGI `send`，在 `http.response.start` 时读取状态码，**不缓冲、不修改响应体**，兼容流式输出；
  - 规则：admin 对 `/agent`、`/credential`、`/model`、`/mcp`、`/skill` 的写操作（2xx）记为 `agent.create/update/delete` 等；`POST /chat/submissions`（2xx）记为 `chat.submit`；
  - 审计写入 fire-and-forget，异常只打日志，不影响请求；
- 运营概览口径：
  - 用户数、活跃用户数：`platform_users`；
  - 智能体数：遍历所有 `role=admin` 用户调用 `app.state.storage.list_agents` 汇总；
  - 今日登录数、今日聊天提交数、近 7 天趋势：`platform_audit_logs` 聚合；
  - 不直接扫描 AgentScope 消息表，避免与内部 schema 耦合。

### 4.9 配置项（`.env`）

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite+aiosqlite:///./data/platform.db` | 生产改为 `postgresql+asyncpg://...` |
| `JWT_SECRET` | 开发随机值（首次写入 `.env`） | 生产必须显式设置 |
| `JWT_EXPIRE_MINUTES` | `10080`（7 天） | |
| `ADMIN_USERNAME` | `admin` | 首次启动创建 |
| `ADMIN_PASSWORD` | `admin123` | 仅开发默认，README 提示修改 |
| `AUTO_CREATE_TABLES` | `true` | 开发自动建平台表 |
| `WORKSPACE_DIR` | `./data/workspaces` | AgentScope 工作区 |
| `REDIS_URL` | 空 | 配置后使用 Redis 消息总线 |
| `CORS_ORIGINS` | `http://localhost:5173,http://localhost:5174` | |
| `USER_WEB_DIST` / `ADMIN_WEB_DIST` | 空 | 存在则静态托管 |

SQLite 开发模式启用 WAL 与 `busy_timeout=5000`，并确保 `./data` 目录在启动时创建，避免平台引擎与 AgentScope 存储并发写入时出现 database is locked（Windows 尤其明显）。

### 4.10 错误处理

- 参数错误：422（FastAPI/Pydantic）；
- 未认证：401；跨角色越权：403；资源不存在：404；登录冲突：409（用户名重复）、401（密码错误）；
- AgentScope 内部异常原样透传，平台不包装其响应结构；
- 审计写入、缓存查询失败只记录日志，不阻断请求；
- 前端统一拦截 401 → 清 token → 跳登录页；403 → 提示无权限。

## 5. 前端设计

### 5.1 user-web（用户端）

基于 `examples/web_ui/frontend` 拷贝，技术栈保持 React + Vite + TypeScript + Tailwind + shadcn。

改造点：

1. **认证**：新增 `src/auth/`（AuthProvider、登录页、路由守卫），token 存 `localStorage["ap_token"]`；
2. **API 客户端**：`src/api/client.ts` 把 `X-User-ID` 换成 `Authorization: Bearer`，`baseUrl` 读取 `VITE_API_BASE_URL`（默认空，走 Vite 代理）；
3. **裁剪路由/入口**：v1 只保留 登录 → 智能体列表 → 会话列表 → 聊天；隐藏 Hub、渠道、语音、SOP、定时任务、知识库、MCP、模型配置等入口；
4. **智能体列表**：改为 `GET /api/agents`，拿到 agent 基本信息和平台下发的 `default_chat_model_config`；
5. **会话历史**：沿用 `/sessions/` 列表、重命名、删除；
6. **聊天**：沿用原有提交/SSE 流式逻辑；建会话时把所选智能体的 `default_chat_model_config` 作为 `chat_model_config` 传入，模型选择器隐藏（v1 用户不能改模型）。

Vite 代理：`/api`、`/agent`、`/sessions`、`/chat`、`/workspace` 等前缀转发到 `http://localhost:8000`；生产由后端静态托管或 Nginx。

### 5.2 admin-web（管理端）

新建 `admin-web/`：React + Vite + TS + Ant Design 5 + react-router-dom + axios。

页面：

| 路由 | 页面 | 能力 |
| --- | --- | --- |
| `/login` | 登录 | 仅 role=admin 可进入 |
| `/` | 概览 | 指标卡片 + 近 7 天趋势 + 最近审计 |
| `/users` | 用户管理 | 列表、搜索、新建、启用/禁用、重置密码 |
| `/users/:id` | 用户详情 | 基本信息、分配智能体（穿梭框/多选） |
| `/agents` | 智能体列表 | 名称、模型、状态、已分配人数、创建/编辑/删除 |
| `/agents/new`、`/agents/:id` | 智能体编辑 | 核心字段表单 + 高级 JSON 配置（原始 AgentData） |
| `/models` | 模型管理 | 模型配置列表、新建/编辑（复用 `/model`） |
| `/credentials` | 密钥管理 | 凭据列表、新建/编辑（复用 `/credential`，密钥掩码） |
| `/audit` | 审计日志 | 按用户/动作/时间筛选、分页 |

实现约定：

- 统一 `apiClient`：注入 Bearer token、401 跳登录、错误用 AntD message 提示；
- 路由守卫校验本地用户角色；后端仍强制校验；
- 智能体表单 v1：`name`、`description`、`system_prompt`、模型选择；其余字段通过 JSON 编辑器编辑，避免追平 AgentScope 全量 schema；
- 状态管理先用 React Context + hooks，不引入额外状态库。

## 6. 工程结构

```
my_agent/
├── agentscope-main/          # 官方源码（不改）
├── backend/                  # 平台后端
├── user-web/                 # 用户端（由 examples/web_ui 改造）
├── admin-web/                # 管理端
├── docs/superpowers/specs/   # 设计文档
├── docker-compose.yml        # postgres + redis（可选）
├── .env.example
└── README.md
```

- 后端 Python 依赖用 uv 管理，`agentscope` 指向本地源码：
  ```toml
  [tool.uv.sources]
  agentscope = { path = "../agentscope-main", editable = true }
  ```
- 前端各自独立 `package.json`，包管理器 pnpm；
- 根 README 给出三条启动命令：后端、用户端、管理端，以及初始管理员账号。

## 7. 测试策略

**后端**

- pytest + pytest-asyncio + httpx `ASGITransport`；
- fixture：临时 SQLite、临时工作区、`InMemoryMessageBus`、关闭 scheduler/channel worker、不启用知识库；
- 覆盖：
  1. 登录成功/失败、禁用用户拒绝、token 过期；
  2. 普通用户访问 `/api/admin/*` 返回 403；
  3. 用户 `GET /agent/` 只返回被分配智能体（直接经 storage 播种 agent 与分配记录）；
  4. 分配接口全量替换语义与唯一约束；
  5. 审计日志写入与筛选；
  6. 伪造 `X-User-ID` 被中间件覆盖。
- 不依赖真实 LLM：聊天链路的集成测试留到有模型凭据的手工联调，自动化只验证鉴权与路由可达。

**前端**

- `pnpm build` + `tsc --noEmit` 必须通过；
- 手工冒烟：登录 → 看到授权智能体 → 建会话 → 发消息 → 历史列表。

**联调验收**

- 按 1.1 的六条验收标准逐项走通。

## 8. 风险与验证顺序

| 风险 | 影响 | 应对 |
| --- | --- | --- |
| 跨属主智能体会话/凭据解析不符合预期 | 用户无法使用管理员发布的智能体 | 已确认 `create_session` 走 `access.resolve_agent`、聊天运行时走 `access.resolve_credential(viewer_id, ...)`；平台按"分配表 + 默认模型"同时共享 agent 与 credential。实施第一步写集成测试验证 |
| `create_app()` lifespan 与平台初始化顺序 | 服务层未初始化导致 500 | 使用组合 lifespan 包装原 lifespan；启动日志确认 chat_service 就绪 |
| web_ui 依赖重（VAD patch、音频等） | 安装慢/构建失败 | 拷贝后按需删除语音/实时相关依赖与代码 |
| Windows 环境（路径、ripgrep、uv） | 本地跑不起来 | README 明确 Python/Node 版本；工作区用绝对路径；必要时跳过 ripgrep 相关工具 |
| AgentScope 2.0 仍在演进 | 接口变动 | 固定使用仓库内 `agentscope-main` 源码，不跟 PyPI |

## 9. 实施里程碑

| 里程碑 | 内容 | 产出 |
| --- | --- | --- |
| M1 | 后端骨架：配置、平台表、认证、中间件、种子管理员 | 可登录、`/api/auth/me` 可用 |
| M2 | 接入 AgentScope 运行时 + access policy + 角色守卫 | 管理员可创建智能体，用户只能看到被分配的 |
| M3 | 管理端 API：用户、分配、统计、审计 | 后端功能闭环 |
| M4 | admin-web 页面 | 管理端可用 |
| M5 | user-web 改造：登录、列表、会话、聊天 | 用户端可用 |
| M6 | 联调、种子数据、README、测试 | 达到验收标准 |

## 10. 待确认事项

无。本文档确认后进入实施计划（writing-plans）。
