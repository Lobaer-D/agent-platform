# RoBo 后端 API 文档

> 适用仓库：`Lobaer-D/robo`（当前分支 `master`）
> 文档生成日期：2026-12-11
> 对应后端版本：`agent-platform-backend 0.1.0`

本文档描述 RoBo 后端对外提供的全部 HTTP API，包括平台自有接口（`/api/**`）与 AgentScope 内核接口（`/sessions`、`/chat`、`/workspace` 等）。

- 后端框架：FastAPI + Uvicorn
- 数据存储：SQLAlchemy Async（SQLite / PostgreSQL）
- 默认直连地址：`http://localhost:8000`
- 容器部署入口：
  - 用户端：`http://localhost:8081`
  - 管理端：`http://localhost:8080/admin/`
  - 两个前端容器都会把 API 前缀同源反向代理到 `backend:8000`
- 在线接口文档（公开）：
  - Swagger UI：`GET /docs`
  - ReDoc：`GET /redoc`
  - OpenAPI JSON：`GET /openapi.json`

### 在 Swagger UI 中调试

1. 打开 `http://localhost:8000/docs`。
2. 展开 `POST /api/auth/login`，点击 **Try it out**，用管理员或普通用户账号登录，复制响应中的 `access_token`。
3. 点击页面右上角的 **Authorize**，粘贴 `access_token`（不需要手动加 `Bearer ` 前缀），点击 **Authorize**。
4. 之后所有受保护接口的 **Try it out** 都会自动携带 `Authorization: Bearer <token>`。

`GET /health` 与 `POST /api/auth/login` 是公开接口，不会要求令牌。

---

## 目录

- [1. 总览](#1-总览)
- [2. 认证与权限](#2-认证与权限)
- [3. 通用约定](#3-通用约定)
- [4. 核心业务流程](#4-核心业务流程)
- [5. 接口参考](#5-接口参考)
  - [5.1 认证 `/api/auth`](#51-认证-apiauth)
  - [5.2 用户侧智能体 `/api/agents`](#52-用户侧智能体-apiagents)
  - [5.3 空间 `/api/agents/{agent_id}/spaces`](#53-空间-apiagentsagent_idspaces)
  - [5.4 用户工作区根 `/api/workspace`](#54-用户工作区根-apiworkspace)
  - [5.5 管理端：用户 `/api/admin/users`](#55-管理端用户-apiadminusers)
  - [5.6 管理端：智能体预设 `/api/admin/agents`](#56-管理端智能体预设-apiadminagents)
  - [5.7 管理端：MCP / 技能市场 `/api/admin/market`](#57-管理端mcp--技能市场-apiadminmarket)
  - [5.8 管理端：统计与审计 `/api/admin`](#58-管理端统计与审计-apiadmin)
  - [5.9 管理端：会话追踪 `/api/admin/traces`](#59-管理端会话追踪-apiadmintraces)
  - [5.10 会话 `/sessions`](#510-会话-sessions)
  - [5.11 聊天 `/chat`](#511-聊天-chat)
  - [5.12 智能体配置 `/agent`](#512-智能体配置-agent)
  - [5.13 凭据 `/credential`](#513-凭据-credential)
  - [5.14 模型目录 `/model` 等](#514-模型目录-model-等)
  - [5.15 MCP / 技能 / Hub](#515-mcp--技能--hub)
  - [5.16 工作区 `/workspace`](#516-工作区-workspace)
  - [5.17 知识库 `/knowledge_bases`](#517-知识库-knowledge_bases)
  - [5.18 定时任务 `/schedule`](#518-定时任务-schedule)
  - [5.19 SOP `/sop`](#519-sop-sop)
  - [5.20 语音 `/voice-profile` `/asr` `/realtime`](#520-语音-voice-profile-asr-realtime)
  - [5.21 渠道 `/channels`](#521-渠道-channels)
  - [5.22 后台任务 `/background-tasks`](#522-后台任务-background-tasks)
  - [5.23 健康检查 `/health`](#523-健康检查-health)
- [6. SSE 事件参考](#6-sse-事件参考)
- [7. 关键数据模型](#7-关键数据模型)
- [8. 错误码与状态码](#8-错误码与状态码)
- [9. 审计事件](#9-审计事件)
- [10. 附录](#10-附录)

---

## 1. 总览

### 1.1 两套 API

| 前缀 | 来源 | 用途 | 典型调用方 |
|---|---|---|---|
| `/api/**` | RoBo 平台自有路由 | 登录、用户/智能体分配、空间、管理端配置、市场、统计、追踪 | 用户端、管理端 |
| `/agent` `/sessions` `/chat` `/workspace` `/knowledge_bases` `/mcp` `/skill` `/hub` `/credential` `/model` `/schedule` `/sop` `/channels` `/voice-profile` `/asr` `/realtime` `/background-tasks` `/health` | AgentScope 内核路由 | 智能体配置、会话、流式对话、工作区文件、知识库、MCP/技能库、定时任务、SOP、渠道、语音 | 用户端、管理端、内部服务 |

> **重要区别**
> - `/api/agents/**` 是「用户看到的智能体」：只能看到管理员分配给自己的智能体，创建会话时由服务端套用管理员预设。
> - `/agent/**` 是「AgentScope 智能体配置」：创建、修改、删除智能体本身。本部署中**写操作仅管理员可用**（见 2.3）。

### 1.2 路径前缀一览

```text
/api/auth/**
/api/admin/users/**
/api/admin/agents/**
/api/admin/market/**
/api/admin/stats/**
/api/admin/audit-logs
/api/admin/traces/**
/api/agents/**
/api/workspace/root

/agent/**
/sessions/**
/chat/**
/background-tasks/**
/channels/**
/credential/**
/model/**
/embedding-model/**
/tts-model/**
/asr-model/**
/asr/**
/realtime/**
/mcp/**
/skill/**
/workspace/**
/hub/**
/knowledge_bases/**
/voice-profile/**
/schedule/**
/sop/**
/health
```

### 1.3 静态资源

后端在配置了 `USER_WEB_DIST` / `ADMIN_WEB_DIST` 时还会托管前端：

| 路径 | 内容 |
|---|---|
| `/` | 用户端 SPA（`USER_WEB_DIST`） |
| `/admin` | 管理端 SPA（`ADMIN_WEB_DIST`） |

SPA 路由在找不到静态文件时会回退到 `index.html`。

---

## 2. 认证与权限

### 2.1 登录与令牌

平台使用 **JWT（HS256）**。登录成功后，后续请求在请求头携带：

```http
Authorization: Bearer <access_token>
```

令牌载荷：

```json
{
  "sub": "<user_id>",
  "username": "alice",
  "role": "user",
  "iat": 1765000000,
  "exp": 1765604800
}
```

- 默认有效期：`JWT_EXPIRE_MINUTES`，默认 `10080` 分钟（7 天）。
- 签名密钥：`JWT_SECRET`。
- 角色：`admin`、`user`。
- 用户状态：`active`、`disabled`。被禁用用户的已签发令牌会在下一次请求时被拒绝（用户状态缓存 60 秒）。

### 2.2 认证中间件行为

`AuthMiddleware` 对所有 HTTP/WebSocket 请求生效，规则如下：

**无需认证的路径**

| 路径 / 条件 | 说明 |
|---|---|
| `/health` | 健康检查 |
| `/api/auth/login` | 登录 |
| `/docs`、`/redoc`、`/openapi.json` | 在线文档 |
| 非 API 前缀的 `GET` / `HEAD` | SPA 静态资源与前端路由 |
| `GET /chat/**` 且 `Accept: text/html` | 浏览器直接打开用户端深链 |
| `GET /workspace/files?token=...` 且无 `Authorization` | 浏览器原生下载，使用工作区下载令牌 |
| `OPTIONS` | CORS 预检 |

**其余请求**必须携带有效 Bearer JWT，否则返回：

```json
{ "detail": "Not authenticated." }
```

状态码 `401`。

**身份注入**

认证通过后，中间件会把用户信息写入请求上下文，并**覆盖** `x-user-id` 请求头：

```http
x-user-id: <user_id>
```

AgentScope 内核路由通过该请求头识别用户。**客户端不需要也不应该自己发送 `x-user-id`**；OpenAPI 中把它标为必填，是内核路由的声明，平台中间件会负责填充。

### 2.3 角色与写权限限制

除平台自有管理端路由（内部已 `Depends(require_admin)`）外，中间件还做了一层统一保护：

| 限制 | 适用对象 | 结果 |
|---|---|---|
| 写操作仅管理员 | `POST/PUT/PATCH/DELETE` 命中 `/agent`、`/credential`、`/model`、`/embedding-model`、`/tts-model`、`/asr-model`、`/mcp`、`/skill`、`/hub`、`/voice-profile`、`/knowledge_bases`、`/workspace/mcp`、`/workspace/skill` | 非管理员返回 `403 {"detail":"Admin only."}` |
| 会话只能改名 | `PATCH /sessions/**` | 非管理员请求体只允许 `{"name": ...}`，否则 `403 {"detail":"用户不能修改智能体配置。"}` |
| 不能指定工作空间 | `POST /sessions/**` | 非管理员请求体携带非空 `workspace_id` 时返回 `403 {"detail":"用户不能指定工作空间。"}` |
| 文件路径边界 | `GET /workspace/directories`、`GET /workspace/files`、`POST /workspace/files/download-token` | `path` 必须位于该用户会话的工作区内，否则 `403 {"detail":"不能访问工作区外的文件。"}` |

> 结论：普通用户应通过 `POST /api/agents/{agent_id}/sessions` 创建会话，而不是直接调用 `POST /sessions/`。

### 2.4 资源访问策略

`EnterpriseAccessPolicy` 定义了用户可见的资源：

- **智能体**：`AgentAssignment` 中分配给该用户的智能体（只读）。
- **凭据 / 知识库**：该用户被分配智能体的管理员预设中引用到的凭据和知识库（只读）。

因此用户侧接口返回的模型配置、知识库、MCP、技能均来自管理员预设，用户不能自行替换。

### 2.5 登出

服务端不维护令牌黑名单。登出 = 客户端删除本地令牌。如需强制失效，管理员可禁用用户或修改 `JWT_SECRET`（会使所有令牌失效）。

---

## 3. 通用约定

### 3.1 请求头

| 请求头 | 是否必填 | 说明 |
|---|---|---|
| `Authorization: Bearer <token>` | 除公开路径外必填 | JWT |
| `Content-Type: application/json` | JSON 请求体时 | |
| `Content-Type: multipart/form-data` | 文件上传时 | |
| `Accept: text/event-stream` | 订阅 SSE 时建议 | |

### 3.2 错误格式

FastAPI 统一错误：

```json
{ "detail": "用户名或密码错误" }
```

参数校验失败（`422`）：

```json
{
  "detail": [
    {
      "loc": ["body", "name"],
      "msg": "Field required",
      "type": "value_error.missing"
    }
  ]
}
```

业务错误大多为中文 `detail`，可直接展示给用户。

### 3.3 分页

项目中有三种分页风格，按接口而定：

| 风格 | 参数 | 响应字段 | 使用位置 |
|---|---|---|---|
| 页码分页 | `page`（从 1 开始）、`page_size` | `items` / `total` / `page` / `page_size` | 管理端用户、审计日志、追踪 |
| 页码分页（领域命名） | `page`、`page_size`、`orderby`、`desc` | `documents` / `chunks` / `schedules` 等 + `total` | 知识库、定时任务等 |
| 游标分页 | `before`（消息 ID）、`limit` | `has_more`、`next_before` / `event_cursor` | 会话消息、Hub 卡片 |

上限约定：

- 管理端用户列表 `page_size` 最大 `100`
- 审计日志 `page_size` 最大 `100`
- 追踪会话 `page_size` 最大 `50`
- 追踪消息 `limit` 最大 `50`
- 会话消息 `limit` 默认 `50`，最大 `200`

### 3.4 时间与 ID

- 时间：ISO 8601 字符串。平台数据库存 **naive UTC**，接口返回的 `created_at` / `updated_at` 通常不带时区后缀。
- 用户侧默认会话名使用 **北京时间（UTC+8）** 格式化：`YYYY-MM-DD HH:MM:SS`。
- ID：字符串。平台自有实体多为 32 位十六进制 UUID（`uuid4().hex`）；AgentScope 实体使用其自身生成的字符串 ID。

### 3.5 审计

平台通过 `AuditMiddleware` 自动记录部分写操作（仅在响应 2xx 时写入），详见 [9. 审计事件](#9-审计事件)。

---

## 4. 核心业务流程

### 4.1 管理员首次配置

```text
1. POST /api/auth/login                        # 使用 ADMIN_USERNAME / ADMIN_PASSWORD 登录
2. POST /credential/                           # 创建模型凭据（OpenAI、DashScope 等）
3. POST /agent/                                # 创建 AgentScope 智能体
4. POST /knowledge_bases/                      # （可选）创建知识库并上传文档
5. PUT  /api/admin/agents/{agent_id}/preset?owner_id=<admin_id>
                                               # 绑定模型、MCP、技能、知识库、权限模式
6. PUT  /api/admin/users/{user_id}/agents      # 把智能体分配给普通用户
```

### 4.2 用户开始一次对话

```text
1. POST /api/auth/login
2. GET  /api/agents                            # 查看分配给我的智能体
3. POST /api/agents/{agent_id}/sessions        # 创建会话（服务端套用预设）
4. GET  /sessions/{session_id}/stream?agent_id=...   # 先建立 SSE 连接
5. POST /chat/                                 # 发送消息，立即返回 queued
6. SSE 收到 REPLY_START / TEXT_BLOCK_DELTA / ... / REPLY_END
7. GET  /sessions/{session_id}/messages        # 断线重连后补齐历史
```

> 推荐先建立 SSE 再发消息，避免丢失首帧。SSE 连接会一直保持，同一会话的后续多轮对话复用同一连接。

### 4.3 用户侧空间

空间（Space）是用户在某智能体下的一块独立工作区：

```text
POST /api/agents/{agent_id}/spaces              # 创建空间
POST /api/agents/{agent_id}/sessions            # body: {"space_id": "<space_id>"}
```

临时会话不创建空间记录；是否共享工作区/沙箱由服务端 `SANDBOX_ISOLATION` 决定。

### 4.4 curl 示例

```bash
BASE=http://localhost:8000

# 登录
TOKEN=$(curl -s -X POST "$BASE/api/auth/login" \
  -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"admin123"}' | jq -r .access_token)

# 我的智能体
curl -s "$BASE/api/agents" -H "Authorization: Bearer $TOKEN"

# 创建会话
SESSION=$(curl -s -X POST "$BASE/api/agents/$AGENT_ID/sessions" \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{}' | jq -r .session_id)

# 订阅事件流（另一个终端）
curl -N "$BASE/sessions/$SESSION/stream?agent_id=$AGENT_ID" \
  -H "Authorization: Bearer $TOKEN"

# 发送一条消息
curl -s -X POST "$BASE/chat/" \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d "{
    \"agent_id\": \"$AGENT_ID\",
    \"session_id\": \"$SESSION\",
    \"input\": {
      \"name\": \"user\",
      \"role\": \"user\",
      \"content\": [{\"type\": \"text\", \"text\": \"你好\"}]
    }
  }"
```

---

## 5. 接口参考

> 标记说明：
> - **用户**：任意已登录用户
> - **管理员**：`role=admin`
> - 请求体中的 `*` 表示必填字段。

### 5.1 认证 `/api/auth`

#### `POST /api/auth/login`

登录并签发 JWT。

- 认证：公开
- 请求体：

```json
{
  "username": "admin",
  "password": "admin123"
}
```

- 成功 `200`：

```json
{
  "access_token": "<jwt>",
  "token_type": "bearer",
  "user": {
    "id": "2f1c...",
    "username": "admin",
    "display_name": "管理员",
    "role": "admin"
  }
}
```

- 错误：
  - `401 {"detail":"用户名或密码错误"}`
  - `403 {"detail":"账号已禁用"}`

登录成功与失败都会写审计（`login` / `login_failed`），并更新 `last_login_at`。

#### `GET /api/auth/me`

返回当前登录用户。

- 认证：用户
- 响应 `200`：`UserOut`（`id`、`username`、`display_name`、`role`）

#### `POST /api/auth/password`

修改自己的密码。

- 认证：用户
- 请求体：

```json
{
  "old_password": "old-pass",
  "new_password": "new-pass"
}
```

- `new_password` 最少 6 位。
- 成功 `204`；原密码错误 `400 {"detail":"原密码错误"}`。

---

### 5.2 用户侧智能体 `/api/agents`

#### `GET /api/agents`

列出分配给当前用户的智能体。

- 认证：用户
- 响应 `200`：

```json
{
  "items": [
    {
      "owner_id": "<管理员用户 id>",
      "agent_id": "<智能体 id>",
      "name": "客服助手",
      "system_prompt": "...",
      "default_chat_model_config": {
        "type": "openai_chat",
        "credential_id": "...",
        "model": "gpt-4o",
        "model_class": "",
        "parameters": {}
      },
      "mcp_count": 2,
      "skill_count": 1,
      "knowledge_base_count": 1
    }
  ],
  "total": 1
}
```

`default_chat_model_config` 为管理员预设中的主模型配置；未配置时为 `null`。

#### `GET /api/agents/{agent_id}`

获取单个已分配智能体，响应结构与列表项一致。

- 认证：用户
- 未分配或不存在：`404 {"detail":"智能体不存在"}`

#### `POST /api/agents/{agent_id}/sessions`

创建（或恢复）一个已经套用管理员预设的会话。

- 认证：用户
- 请求体（可省略）：

```json
{ "space_id": "<可选，用户自己的空间 id>" }
```

- 成功 `201`：

```json
{
  "session_id": "<会话 id>",
  "space_id": "<空间 id 或 null>",
  "warnings": []
}
```

- 行为：
  - 校验智能体已分配、预设主模型存在、预设引用的凭据仍存在。
  - 会话工作区按 `SANDBOX_ISOLATION` 计算；空间会话使用空间 ID 作为工作区 ID。
  - 默认会话名为北京时间 `YYYY-MM-DD HH:MM:SS`。
  - 工作区/沙箱**惰性创建**，不会阻塞本次响应；可能触发后台预热。
  - 写审计 `session.create`。
- 错误：
  - `404 智能体不存在`
  - `404 空间不存在`
  - `409 智能体尚未配置默认模型，请联系管理员。`
  - `409 智能体配置引用的凭据已不存在：<credential_id>`

---

### 5.3 空间 `/api/agents/{agent_id}/spaces`

空间用于把同一智能体下的会话按项目/主题隔离到不同工作区。

空间对象：

```json
{
  "id": "<space_id>",
  "name": "项目 A",
  "auto_created": false,
  "session_count": 3,
  "last_active_at": "2026-12-11T10:00:00"
}
```

| 方法 | 路径 | 说明 | 请求体 | 成功响应 |
|---|---|---|---|---|
| `GET` | `/api/agents/{agent_id}/spaces` | 列出我的空间 | — | `{ "items": [空间对象] }` |
| `POST` | `/api/agents/{agent_id}/spaces` | 创建空间 | `{ "name": "项目 A" }`（可空，默认「新空间」） | `201` 空间对象 |
| `PATCH` | `/api/agents/{agent_id}/spaces/{space_id}` | 重命名空间 | `{ "name": "新名称" }`（必填，1–128 字符） | 空间对象 |
| `DELETE` | `/api/agents/{agent_id}/spaces/{space_id}` | 删除空间 | — | `204` |

行为与限制：

- 所有接口要求该智能体已分配给当前用户。
- `name` 最大 128 字符；空白名称在创建时回退为「新空间」，重命名时返回 `400`。
- 删除时若空间下仍有会话：`409 {"detail":"空间下还有会话，请先删除会话。"}`
- 删除时若空间目录仍有用户文件：`409 {"detail":"空间下还有文件，请先清理文件。"}`
- 创建、重命名、删除分别写审计 `space.create`、`space.rename`、`space.delete`。
- 历史自动创建的空空间会被惰性清理，不再出现在列表中。

---

### 5.4 用户工作区根 `/api/workspace`

#### `GET /api/workspace/root`

返回当前后端视角下该用户的文件根路径。

- 认证：用户
- 响应 `200`：

```json
{ "path": "/workspace" }
```

- `local` 后端返回宿主机目录；沙箱后端返回沙箱内固定路径（通常是 `/workspace`）。

---

### 5.5 管理端：用户 `/api/admin/users`

全部接口要求 `role=admin`。

用户对象：

```json
{
  "id": "<user_id>",
  "username": "alice",
  "display_name": "Alice",
  "role": "user",
  "status": "active",
  "assigned_agents": 2,
  "last_login_at": "2026-12-11T09:00:00",
  "created_at": "2026-12-01T08:00:00"
}
```

#### `GET /api/admin/users`

- 查询参数：

| 参数 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `query` | string | `""` | 按用户名模糊搜索 |
| `page` | int | `1` | 页码 |
| `page_size` | int | `20` | 每页数量，最大 `100` |

- 响应：

```json
{ "items": [用户对象], "total": 12, "page": 1, "page_size": 20 }
```

#### `POST /api/admin/users`

创建用户。

```json
{
  "username": "alice",
  "password": "secret123",
  "display_name": "Alice",
  "role": "user"
}
```

- `username` 3–64 字符，唯一；`password` 最少 6 位；`role` 为 `admin` / `user`。
- 成功 `201` 用户对象；用户名重复 `409 {"detail":"用户名已存在"}`。
- 写审计 `user.create`。

#### `PATCH /api/admin/users/{user_id}`

更新显示名、状态、角色。请求体字段均可选：

```json
{
  "display_name": "Alice W.",
  "status": "active",
  "role": "admin"
}
```

- 不能降级自己：`400 不能降级自己`
- 不能禁用自己：`400 不能禁用自己`
- 不能降级/禁用最后一个管理员：`400 不能降级最后一个管理员` / `400 不能禁用最后一个管理员`
- 写审计 `user.update`。

#### `POST /api/admin/users/{user_id}/reset-password`

```json
{ "new_password": "new-secret" }
```

- 成功 `204`；写审计 `user.reset_password`。

#### `DELETE /api/admin/users/{user_id}`

级联清理该用户的数据：

- 删除其全部会话
- 删除其凭据、语音档案
- 删除其追踪快照
- 删除其空间目录与空间记录
- 删除沙箱分配记录与智能体分配记录

限制：

- 不能删除自己：`400 不能删除自己`
- 不能删除最后一个管理员：`400 不能删除最后一个管理员`
- 名下仍有智能体：`409 该用户名下仍有智能体，请先删除或转移`
- 名下仍有知识库：`409 该用户名下仍有知识库，请先删除`

成功 `204`，写审计 `user.delete`。

#### `GET /api/admin/users/{user_id}/agents`

查看用户被分配的智能体。

```json
{
  "items": [{ "owner_id": "<admin_id>", "agent_id": "<agent_id>" }],
  "total": 1
}
```

#### `PUT /api/admin/users/{user_id}/agents`

整体替换用户的智能体分配（全量覆盖）。

```json
{
  "agents": [
    { "owner_id": "<admin_id>", "agent_id": "<agent_id>" }
  ]
}
```

- 属主必须是管理员，且智能体必须存在，否则 `400`。
- 响应：

```json
{ "items": [...], "total": 1 }
```

- 写审计 `agent.assign`。

---

### 5.6 管理端：智能体预设 `/api/admin/agents`

全部接口要求 `role=admin`。预设（Preset）是平台在 AgentScope 会话之上补齐的配置层：模型、MCP、技能、知识库、语音、权限模式。

管理端智能体对象：

```json
{
  "owner_id": "<admin_id>",
  "agent_id": "<agent_id>",
  "name": "客服助手",
  "system_prompt": "...",
  "chat_model_config": { "...": "..." },
  "assigned_users": 3,
  "mcp_count": 1,
  "skill_count": 2,
  "knowledge_base_count": 1
}
```

| 方法 | 路径 | 说明 | 关键参数 |
|---|---|---|---|
| `GET` | `/api/admin/agents` | 列出所有管理员的全部智能体 | — |
| `GET` | `/api/admin/agents/{agent_id}/preset` | 读取预设 | `owner_id`（query，必填） |
| `PUT` | `/api/admin/agents/{agent_id}/preset` | 全量保存预设 | `owner_id` + `AgentPreset` |
| `POST` | `/api/admin/agents/{agent_id}/mcps` | 添加 MCP | `owner_id` + `MCPClient` |
| `POST` | `/api/admin/agents/{agent_id}/mcps/from-hub` | 从 Hub 添加 MCP | `owner_id` + `{hub_id, card_id, name?, values}` |
| `POST` | `/api/admin/agents/{agent_id}/mcps/from-market` | 从市场绑定 MCP | `owner_id` + `{market_id, name?}` |
| `DELETE` | `/api/admin/agents/{agent_id}/mcps/{mcp_name}` | 移除 MCP | `owner_id` |
| `PUT` | `/api/admin/agents/{agent_id}/model` | 设置主模型 | `owner_id` + `ChatModelConfigIn` |
| `POST` | `/api/admin/agents/{agent_id}/skills/upload` | 上传技能包 | `owner_id` + multipart `name`、`file` |
| `POST` | `/api/admin/agents/{agent_id}/skills/from-hub` | 从 Hub 添加技能 | `owner_id` + `{hub_id, card_id, name, version?}` |
| `POST` | `/api/admin/agents/{agent_id}/skills/from-market` | 从市场绑定技能 | `owner_id` + `{market_id, name?}` |
| `DELETE` | `/api/admin/agents/{agent_id}/skills` | 移除技能 | `owner_id` + `name`（query，必填） |
| `GET` | `/api/admin/agents/{agent_id}/assignments` | 查看智能体分配用户 | `owner_id` |

#### `GET /api/admin/agents/{agent_id}/preset`

- 查询参数：`owner_id`（智能体属主管理员 ID）
- 响应：

```json
{
  "owner_id": "<admin_id>",
  "agent_id": "<agent_id>",
  "preset": {
    "chat_model_config": { "...": "..." },
    "fallback_chat_model_config": null,
    "tts_model_config": null,
    "asr_model_config": null,
    "realtime_model_config": null,
    "knowledge_config": {
      "knowledge_base_ids": ["<kb_id>"],
      "parameters": {}
    },
    "permission_mode": "default",
    "mcps": [],
    "mcp_market_refs": {},
    "skills": []
  }
}
```

#### `PUT /api/admin/agents/{agent_id}/preset`

请求体为完整 `AgentPreset`（见 [7.4](#74-agentpreset)）。服务端会：

- 校验凭据、知识库均属于该管理员；
- 拒绝 `tts_model_config.voice_profile_id`（预设不能引用个人语音档案）；
- 校验 MCP / 技能名称不重复；
- 保留管理端未回传的市场绑定引用（`mcp_market_refs` 与 `skills[].market_id`）。

成功返回保存后的预设。校验失败 `400`，`detail` 为具体原因。

#### MCP 相关

- 直接添加的请求体是完整的 `MCPClient`：

```json
{
  "name": "filesystem",
  "is_stateful": true,
  "mcp_config": {
    "type": "stdio",
    "command": "npx",
    "args": ["-y", "@modelcontextprotocol/server-filesystem", "/workspace"]
  },
  "enable_tools": null,
  "disable_tools": null,
  "execution_timeout": null,
  "stream_progress": false
}
```

- 从 Hub 添加：`POST .../mcps/from-hub`

```json
{
  "hub_id": "github",
  "card_id": "<card_id>",
  "name": "my-mcp",
  "values": { "GITHUB_TOKEN": "..." }
}
```

- 从市场绑定：`POST .../mcps/from-market`

```json
{ "market_id": "<market_mcp_id>", "name": "可选的新名称" }
```

- 名称冲突：`409 MCP 名称已存在`
- 市场条目不存在：`404 市场中的 MCP 不存在`

#### 模型相关

`PUT /api/admin/agents/{agent_id}/model`：

```json
{
  "type": "openai_chat",
  "credential_id": "<credential_id>",
  "model": "gpt-4o",
  "model_class": "",
  "parameters": {}
}
```

- 凭据不存在：`400 凭据不存在`
- 同时更新 `AgentSettings.chat_model_config` 与预设 JSON。

#### 技能相关

- 上传：`multipart/form-data`
  - `name`：技能名称
  - `file`：`.zip` / `.tar` / `.tar.gz`，包内必须包含 `SKILL.md`
- 从 Hub：`{ "hub_id": "...", "card_id": "...", "name": "...", "version": null }`
- 从市场：`{ "market_id": "...", "name": "可选新名称" }`
- 移除：`DELETE .../skills?owner_id=<id>&name=<技能名>`

技能名称冲突：`409 技能名称已存在：<name>`。

#### `GET /api/admin/agents/{agent_id}/assignments`

```json
{
  "items": [
    { "id": "<user_id>", "username": "alice", "display_name": "Alice" }
  ],
  "total": 1
}
```

---

### 5.7 管理端：MCP / 技能市场 `/api/admin/market`

市场条目独立于智能体：先安装到市场，再绑定到任意智能体。全部接口要求 `role=admin`。

#### MCP 市场

MCP 市场对象：

```json
{
  "id": "<market_mcp_id>",
  "name": "github",
  "description": "GitHub MCP",
  "config": { "...": "MCPClient 序列化结果" },
  "source": "manual | hub",
  "hub_id": "",
  "card_id": "",
  "version": null,
  "created_at": "2026-12-11T09:00:00"
}
```

| 方法 | 路径 | 说明 | 请求 |
|---|---|---|---|
| `GET` | `/api/admin/market/mcps` | 列出市场 MCP | — |
| `POST` | `/api/admin/market/mcps` | 手动添加 | `{ "name"?, "description"?, "config": MCPClient }` |
| `POST` | `/api/admin/market/mcps/from-hub` | 从 Hub 安装 | `{ "hub_id", "card_id", "name"?, "description"?, "values" }` |
| `GET` | `/api/admin/market/mcps/{market_id}` | 详情 | 返回 `{mcp, bound_agents}` |
| `PUT` | `/api/admin/market/mcps/{market_id}` | 更新名称/描述/配置 | `{ "name"?, "description"?, "config"? }` |
| `DELETE` | `/api/admin/market/mcps/{market_id}` | 删除 | 返回 `{ "removed": "<id>" }` |
| `GET` | `/api/admin/market/mcps/{market_id}/tools` | 实时列出工具 | `refresh`（query，可选） |
| `POST` | `/api/admin/market/mcps/{market_id}/tools/{tool_name}/call` | 调试调用工具 | `{ "arguments": {} }` |
| `POST` | `/api/admin/market/mcps/{market_id}/sync` | 把最新配置同步到已绑定智能体 | — |

行为细节：

- 名称唯一；重复返回 `409 MCP 名称已存在：<name>`。
- `GET .../tools` 结果缓存 60 秒；`refresh=true` 强制刷新。连接失败不会抛 500，而是返回：

```json
{ "tools": [], "error": "ConnectionError: ...", "cached": false }
```

- 工具调用返回：

```json
{
  "ok": true,
  "elapsed_ms": 123,
  "content": [{ "type": "text", "text": "..." }],
  "error": null,
  "truncated": false
}
```

  响应超过 256 KiB 时截断并置 `truncated=true`。
- `sync` 返回 `{ "updated_agents": n, "updated_mcps": m }`，写审计 `market.mcp.sync`。
- 更新写审计 `market.mcp.update`。

#### 技能市场

技能市场对象：

```json
{
  "id": "<market_skill_id>",
  "name": "pdf-tools",
  "description": "...",
  "fmt": "zip",
  "source": "upload | hub",
  "hub_id": "",
  "card_id": "",
  "version": null,
  "created_at": "2026-12-11T09:00:00"
}
```

| 方法 | 路径 | 说明 | 请求 |
|---|---|---|---|
| `GET` | `/api/admin/market/skills` | 列出市场技能 | — |
| `POST` | `/api/admin/market/skills/upload` | 上传技能包 | multipart：`name`、`description`、`file` |
| `POST` | `/api/admin/market/skills/from-hub` | 从 Hub 安装 | `{ "hub_id", "card_id", "name"?, "description"?, "version"? }` |
| `GET` | `/api/admin/market/skills/{market_id}` | 详情 | 返回 `{skill, bound_agents}`，含 `archive_size` |
| `PUT` | `/api/admin/market/skills/{market_id}` | 更新名称/描述 | `{ "name"?, "description"? }` |
| `DELETE` | `/api/admin/market/skills/{market_id}` | 删除 | 返回 `{ "removed": "<id>" }` |
| `GET` | `/api/admin/market/skills/{market_id}/files` | 浏览包内文件 | 返回 `{files:[{path,size,is_dir}], total_bytes, error}` |
| `GET` | `/api/admin/market/skills/{market_id}/file` | 读取单个文件 | `path`（query，必填） |
| `POST` | `/api/admin/market/skills/{market_id}/reupload` | 重新上传（仅 `source=upload`） | multipart：`file` |
| `POST` | `/api/admin/market/skills/{market_id}/sync` | 把最新包同步到已绑定智能体 | — |

行为细节：

- 压缩包必须包含 `SKILL.md`，否则 `400`。
- `GET .../file` 最多读取 256 KiB；二进制文件返回 `binary=true`、`content=""`。
- 读取路径会做目录穿越与符号链接校验，非法路径 `400 非法文件路径`。
- `reupload` 仅支持上传来源：`400 只有上传的技能支持重新上传`。
- `sync` 返回 `{ "updated_agents": n, "updated_skills": m }`，写审计 `market.skill.sync`。
- 更新写审计 `market.skill.update`；重新上传写 `market.skill.reupload`。

---

### 5.8 管理端：统计与审计 `/api/admin`

全部接口要求 `role=admin`。

#### `GET /api/admin/stats/overview`

总览统计。

```json
{
  "users_total": 20,
  "users_active": 18,
  "agents_total": 6,
  "assignments_total": 15,
  "today_logins": 7,
  "today_chats": 42,
  "trend": [
    { "date": "2026-12-05", "logins": 3, "chats": 12 }
  ]
}
```

- `trend` 固定返回最近 7 天（含今天），按日期升序。
- `agents_total` 汇总所有管理员名下的智能体。
- `today_chats` 统计审计动作 `chat.submit`。

#### `GET /api/admin/stats/sandboxes`

```json
{
  "states": { "running": 3, "creating": 1, "paused": 0 },
  "active": 4,
  "metrics": { "...": "进程内生命周期计数器" }
}
```

- `states` 来自数据库，重启后仍保留。
- `active = creating + running`。
- `metrics` 为当前进程内存指标，重启归零。

#### `GET /api/admin/audit-logs`

- 查询参数：

| 参数 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `user_id` | string | — | 按操作者过滤 |
| `action` | string | — | 按动作过滤，如 `login`、`chat.submit` |
| `page` | int | `1` | |
| `page_size` | int | `20` | 最大 `100` |

- 响应：

```json
{
  "items": [
    {
      "id": "<log_id>",
      "user_id": "<user_id>",
      "username": "alice",
      "action": "chat.submit",
      "resource_type": "session",
      "resource_id": null,
      "detail": { "agent_id": "..." },
      "ip": "10.0.0.5",
      "created_at": "2026-12-11T09:30:00"
    }
  ],
  "total": 1,
  "page": 1,
  "page_size": 20
}
```

---

### 5.9 管理端：会话追踪 `/api/admin/traces`

全部接口要求 `role=admin`。追踪数据合并「在线会话」与「删除前归档的快照」。

#### `GET /api/admin/traces/langfuse-link`

- 查询参数：`session_id`（必填）
- 响应：

```json
{ "enabled": true, "url": "https://langfuse.example.com/..." }
```

未启用 Langfuse 时 `enabled=false`、`url=null`。

#### `GET /api/admin/traces/sessions`

- 查询参数：

| 参数 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `user_id` | string | 必填 | 目标用户 |
| `agent_id` | string | — | 过滤智能体 |
| `scope` | `live` / `archived` / `all` | `all` | 数据范围 |
| `from` | datetime | — | 起始时间（在线按最后活动，归档按删除时间） |
| `to` | datetime | — | 结束时间 |
| `page` | int | `1` | |
| `page_size` | int | `20` | 最大 `50` |

- 响应：

```json
{
  "items": [
    {
      "session_id": "<id>",
      "source": "live | archived",
      "user_id": "<user_id>",
      "agent_id": "<agent_id>",
      "agent_name": "客服助手",
      "workspace_id": "<workspace_id>",
      "name": "会话名",
      "created_at": "...",
      "updated_at": "...",
      "deleted_at": null,
      "deleted_by_username": null,
      "message_count": null,
      "tool_call_count": null,
      "tool_error_count": null,
      "status": "active | archived"
    }
  ],
  "total": 1,
  "page": 1,
  "page_size": 20
}
```

在线会话的统计字段为 `null`；归档会话带删除前统计。

#### `GET /api/admin/traces/sessions/{session_id}/messages`

- 查询参数：`user_id`（必填）、`agent_id`、`before`、`limit`（默认 `20`，最大 `50`）
- 响应：

```json
{
  "source": "live | archived",
  "session": { "会话条目" },
  "messages": [ { "Msg 对象" } ],
  "has_more": false,
  "next_before": null
}
```

- 每次查看都会写审计 `trace.view`。
- 会话不存在：`404 {"detail":"会话不存在"}`。

#### `GET /api/admin/traces/sessions/{session_id}/summary`

- 查询参数：`user_id`（必填）、`agent_id`
- 响应：

```json
{
  "source": "live | archived",
  "message_count": 20,
  "tool_call_count": 6,
  "tool_error_count": 0,
  "prompt_tokens": 12000,
  "completion_tokens": 3400,
  "total_tokens": 15400,
  "started_at": "...",
  "last_message_at": "...",
  "duration_seconds": 3600,
  "tools": [
    {
      "name": "run_shell",
      "calls": 3,
      "errors": 0,
      "total_duration_ms": 1200,
      "max_duration_ms": 800
    }
  ]
}
```

在线会话统计缓存 60 秒。

#### `GET /api/admin/traces/sessions/{session_id}/operations`

- 查询参数：`user_id`（必填）、`agent_id`
- 响应：

```json
{
  "items": [
    {
      "id": "<audit_id>",
      "action": "session.create",
      "resource_type": "session",
      "resource_id": "<id>",
      "detail": {},
      "session_id": "<id>",
      "correlation": "session | time_window",
      "created_at": "..."
    }
  ],
  "total": 3,
  "truncated": false
}
```

- `correlation=session`：审计记录直接关联该会话。
- `correlation=time_window`：无 `session_id` 但发生在会话时间窗（会话结束 + 5 分钟）内的用户操作。
- 最多返回 500 条，超出时 `truncated=true`。

---

### 5.10 会话 `/sessions`

AgentScope 会话 API。普通用户请优先使用 `POST /api/agents/{agent_id}/sessions`。

#### `GET /sessions/`

- 认证：用户
- 查询参数：`agent_id`（必填）
- 响应：

```json
{
  "sessions": [
    {
      "session": {
        "id": "<session_id>",
        "user_id": "<user_id>",
        "agent_id": "<agent_id>",
        "origin": { "...": "..." },
        "team_id": null,
        "config": {
          "workspace_id": "<workspace_id>",
          "name": "会话名",
          "naming": { "auto": true },
          "cwd": null,
          "chat_model_config": { "...": "..." },
          "fallback_chat_model_config": null,
          "tts_model_config": null,
          "asr_model_config": null,
          "realtime_model_config": null,
          "knowledge_config": null
        },
        "state": {
          "session_id": "...",
          "permission_context": { "...": "..." },
          "tasks_context": { "...": "..." }
        },
        "created_at": "...",
        "updated_at": "..."
      },
      "is_running": false,
      "status": "idle",
      "team": null
    }
  ],
  "total": 1
}
```

- 列表中的 `state.context`、`state.summary`、`state.tool_context` 会被清空，避免返回整段对话。
- `status` 取值：`running`、`idle`、`awaiting_permission`、`awaiting_external_result`。
- `is_running` 已废弃，请使用 `status`。

#### `POST /sessions/`

创建或恢复会话。相同 `(user_id, agent_id, workspace_id)` 三元组只会存在一个会话。

- 认证：用户（但非管理员不能指定 `workspace_id`）
- 请求体：

```json
{
  "agent_id": "<agent_id>",
  "workspace_id": null,
  "name": "可选名称",
  "chat_model_config": {
    "type": "openai_chat",
    "credential_id": "<credential_id>",
    "model": "gpt-4o",
    "model_class": "",
    "parameters": {}
  },
  "fallback_chat_model_config": null,
  "tts_model_config": null,
  "asr_model_config": null,
  "realtime_model_config": null,
  "knowledge_config": null
}
```

- 成功 `201`：

```json
{ "session_id": "<session_id>" }
```

- 普通用户调用时不要传 `workspace_id`，否则 `403`。

#### `PATCH /sessions/{session_id}`

- 查询参数：`agent_id`（必填）
- 请求体（字段均可选，省略表示不修改，传 `null` 表示清空）：

```json
{
  "name": "新名称",
  "chat_model_config": null,
  "fallback_chat_model_config": null,
  "tts_model_config": null,
  "asr_model_config": null,
  "realtime_model_config": null,
  "knowledge_config": null,
  "permission_mode": "default",
  "cwd": null
}
```

- 成功 `200`：`SessionRecord`
- **普通用户只允许修改 `name`**，其他字段会触发 `403`。
- `permission_mode` 取值：`default`、`accept_edits`、`explore`、`bypass`、`dont_ask`。

#### `DELETE /sessions/{session_id}`

- 查询参数：`agent_id`（必填）
- 成功 `204`。删除会话及其关联状态；追踪系统会保留归档快照。
- 写审计 `session.delete`。

#### `POST /sessions/{session_id}/interrupt`

中断正在运行或停在 HITL（等待用户确认）的回复。

- 查询参数：`agent_id`（必填）
- 成功 `202`：

```json
{ "session_id": "<session_id>" }
```

#### `GET /sessions/{session_id}/messages`

- 查询参数：

| 参数 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `agent_id` | string | 必填 | |
| `before` | string | — | 消息 ID 游标，加载更早一页 |
| `offset` | int | — | **已废弃**，始终忽略 |
| `limit` | int | `50` | 1–200 |

- 响应：

```json
{
  "messages": [ { "Msg 对象" } ],
  "event_cursor": "<replay cursor 或 null>",
  "is_running": false,
  "has_more": true
}
```

- `event_cursor` 可直接作为 `GET /sessions/{id}/stream?after=` 的起点。
- `has_more=true` 时，把本页第一条消息的 `id` 作为下一页 `before`。

#### `GET /sessions/{session_id}/status`

- 查询参数：`agent_id`（必填）
- 响应：

```json
{ "session_id": "<id>", "status": "idle" }
```

#### `GET /sessions/{session_id}/stream`

订阅会话事件流（SSE）。

- 查询参数：

| 参数 | 类型 | 说明 |
|---|---|---|
| `agent_id` | string | 必填，会话所属智能体 |
| `after` | string | 可选，只回放该游标之后的事件 |

- 响应：`text/event-stream`
- 帧格式：

```text
data: {"type":"REPLY_START","session_id":"...","reply_id":"...","name":"...","role":"assistant","id":"...","created_at":"..."}

data: {"type":"TEXT_BLOCK_DELTA","reply_id":"...","block_id":"...","delta":"你"}

: 

```

- 每 30 秒发送一次注释帧 `:\n\n` 作为心跳。
- 连接建立后会先回放当前运行的缓冲事件，再持续推送后续事件；同一会话的后续多轮对话复用该连接。
- 事件类型见 [6. SSE 事件参考](#6-sse-事件参考)。

---

### 5.11 聊天 `/chat`

#### `POST /chat/`

触发一次聊天运行（fire-and-forget）。事件通过 `GET /sessions/{session_id}/stream` 推送，本接口响应体不返回事件。

- 认证：用户
- 请求体：

```json
{
  "agent_id": "<agent_id>",
  "session_id": "<session_id>",
  "input": {
    "name": "user",
    "role": "user",
    "content": [
      { "type": "text", "text": "你好" }
    ]
  },
  "client_builtin_tools": [],
  "client_external_tools": []
}
```

`input` 支持四种形式：

| 形式 | 用途 |
|---|---|
| `Msg` | 一条新用户消息，进入 FIFO 队列 |
| `Msg[]` | 多条用户消息，按顺序入队 |
| `UserConfirmResultEvent` | 恢复等待用户确认的 HITL 工具调用 |
| `ExternalExecutionResultEvent` | 回传外部执行结果 |
| `null` | 从当前状态继续 |

- 成功 `200`：

```json
{
  "status": "queued",
  "session_id": "<session_id>",
  "queue_item_id": "<队列项 id>"
}
```

- `status`：普通用户消息为 `queued`；继续/控制类触发为 `started`。
- 错误：
  - `404` 会话不属于当前用户
  - `409` 冲突的直接 `null` 继续
  - `429` 队列配额已满
  - `503` 队列暂时繁忙

#### 聊天队列

| 方法 | 路径 | 说明 | 请求 / 参数 |
|---|---|---|---|
| `GET` | `/chat/queue` | 列出尚未开始执行的用户轮次 | `agent_id`、`session_id`（query，必填） |
| `PATCH` | `/chat/queue/order` | 重排队列（必须提交完整排列） | `{agent_id, session_id, item_ids}` |
| `POST` | `/chat/queue/{item_id}/steer` | 用一个待执行轮次引导当前回复 | `{agent_id, session_id, reply_id}` |
| `PATCH` | `/chat/queue/{item_id}` | 修改待执行轮次 | `{agent_id, session_id, input}` |
| `DELETE` | `/chat/queue/{item_id}` | 删除待执行轮次 | `agent_id`、`session_id`（query） |

队列响应：

```json
{
  "items": [
    {
      "id": "<queue_item_id>",
      "created_at": "2026-12-11T09:30:00",
      "input": { "Msg 对象或 Msg 数组" },
      "state": "queued",
      "error": null
    }
  ]
}
```

- 已经开始执行的项不能编辑/删除，返回 `409`。
- `state` 取值：`queued`、`steering`、`failed`。

---

### 5.12 智能体配置 `/agent`

AgentScope 智能体本身（名称、系统提示词、聊天配置）。**写操作仅管理员**。

| 方法 | 路径 | 说明 | 认证 |
|---|---|---|---|
| `GET` | `/agent/schema` | 旧版分区 JSON Schema（已废弃） | 用户 |
| `GET` | `/agent/schema/v2` | `AgentData` 完整 JSON Schema | 用户 |
| `GET` | `/agent/` | 列出可见智能体 | 用户 |
| `POST` | `/agent/` | 创建智能体 | 管理员 |
| `PATCH` | `/agent/{agent_id}` | 更新智能体 | 管理员 |
| `DELETE` | `/agent/{agent_id}` | 删除智能体 | 管理员 |

#### `GET /agent/`

响应：

```json
{
  "agents": [
    {
      "id": "<agent_id>",
      "user_id": "<owner_id>",
      "source": "user",
      "data": {
        "name": "客服助手",
        "system_prompt": "You're a helpful assistant.",
        "chat_config": { "...": "..." }
      },
      "editable": true,
      "created_at": "...",
      "updated_at": "..."
    }
  ],
  "total": 1
}
```

`editable` 表示当前查看者是否有权修改。

#### `POST /agent/`

```json
{
  "name": "客服助手",
  "system_prompt": "你是一名耐心的客服。",
  "chat_config": {
    "context_config": null,
    "react_config": null,
    "invite_config": null
  }
}
```

- 成功 `201`：

```json
{ "agent_id": "<agent_id>" }
```

- 旧的顶层 `context_config` / `react_config` / `invite_config` 仍兼容，但已废弃，推荐放进 `chat_config`。

#### `PATCH /agent/{agent_id}`

字段均可选；`chat_config` 中只替换显式提供的子配置。

#### `DELETE /agent/{agent_id}`

成功 `204`。

---

### 5.13 凭据 `/credential`

模型 API Key 等敏感配置。**写操作仅管理员**。

| 方法 | 路径 | 说明 | 认证 |
|---|---|---|---|
| `GET` | `/credential/schemas` | 所有凭据类型的 JSON Schema | 用户 |
| `GET` | `/credential/` | 列出可见凭据 | 用户 |
| `POST` | `/credential/` | 创建凭据 | 管理员 |
| `PATCH` | `/credential/{credential_id}` | 更新凭据 | 管理员 |
| `DELETE` | `/credential/{credential_id}` | 删除凭据 | 管理员 |

凭据对象：

```json
{
  "id": "<credential_id>",
  "user_id": "<owner_id>",
  "data": {
    "type": "openai",
    "name": "OpenAI 主账号",
    "api_key": "sk-..."
  },
  "editable": true,
  "created_at": "...",
  "updated_at": "..."
}
```

- 对共享凭据，`data` 会被脱敏，只保留 `type` 与 `name`。
- 创建请求：`{ "data": { ... } }`，成功 `201` `{ "credential_id": "<id>" }`。
- 更新请求：`{ "data": { ... } }`。

---

### 5.14 模型目录 `/model` 等

这些接口用于查询某类凭据下可用的模型卡片，均无需写权限。

| 方法 | 路径 | 说明 | 查询参数 |
|---|---|---|---|
| `GET` | `/model/` | 聊天模型候选 | `provider`（必填，凭据类型） |
| `GET` | `/embedding-model/` | 嵌入模型候选 | `provider`（必填） |
| `GET` | `/tts-model/` | TTS 模型候选 | `provider`（必填） |
| `GET` | `/asr-model/` | ASR 模型候选（批量 + 实时） | `provider`（必填） |
| `GET` | `/realtime/models` | 实时语音模型候选 | `provider`（必填） |

聊天模型响应示例：

```json
{
  "models": [
    {
      "type": "chat_model",
      "model_class": "openai_chat",
      "name": "gpt-4o",
      "label": "GPT-4o",
      "status": "active",
      "deprecated_at": null,
      "release_date": null,
      "input_types": ["text/plain"],
      "output_types": ["text/plain"],
      "context_size": 128000,
      "output_size": 16384,
      "parameter_schema": {},
      "parameters_overrides": {}
    }
  ],
  "total": 1
}
```

`provider` 不存在时返回 `404`。

---

### 5.15 MCP / 技能 / Hub

#### 用户库 `/mcp`、`/skill`

| 方法 | 路径 | 说明 | 认证 |
|---|---|---|---|
| `GET` | `/mcp` | 我安装的 MCP，按名称排序 | 用户 |
| `PATCH` | `/mcp/{mcp_id}` | 重命名、启用/禁用、更新参数 | 管理员 |
| `DELETE` | `/mcp/{mcp_id}` | 从库中删除 | 管理员 |
| `GET` | `/skill` | 我安装的技能，按名称排序 | 用户 |
| `GET` | `/skill/{skill_id}` | 技能详情（含 `SKILL.md`） | 用户 |
| `DELETE` | `/skill/{skill_id}` | 从库中删除 | 管理员 |

`PATCH /mcp/{mcp_id}` 请求体：

```json
{
  "name": "新名称",
  "values": { "API_KEY": "..." },
  "enabled": true
}
```

- `name` 需匹配 `[a-zA-Z0-9_-]+` 且对当前用户唯一。
- `values` 会合并到已保存的输入上，只需传变更的键。

#### Hub 目录 `/hub`

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/hub/mcp` | 已注册的 MCP Hub 列表 |
| `GET` | `/hub/mcp/{hub_id}/cards` | 浏览/搜索 MCP 卡片（`q`、`cursor`、`limit`，默认 20） |
| `GET` | `/hub/mcp/{hub_id}/cards/{card_id}` | MCP 卡片详情（含 `inputs_schema`） |
| `POST` | `/hub/mcp/{hub_id}/cards/{card_id}/install` | 安装到我的库 |
| `GET` | `/hub/skill` | 已注册的技能 Hub 列表 |
| `GET` | `/hub/skill/{hub_id}/cards` | 浏览/搜索技能卡片 |
| `GET` | `/hub/skill/{hub_id}/cards/{card_id}` | 技能卡片详情（含 `SKILL.md`） |
| `POST` | `/hub/skill/{hub_id}/cards/{card_id}/install` | 安装到我的库（`name` 可选） |

安装 MCP 请求体：

```json
{
  "name": "可选安装名",
  "values": { "GITHUB_TOKEN": "..." }
}
```

分页响应：

```json
{ "cards": [ { "卡片对象" } ], "next_cursor": null }
```

Hub 安装是写操作，本部署中仅管理员可用。

---

### 5.16 工作区 `/workspace`

工作区接口都通过 `agent_id` + `session_id` 定位会话工作区。

#### MCP / 技能

| 方法 | 路径 | 说明 | 请求 |
|---|---|---|---|
| `GET` | `/workspace/mcp` | 列出工作区 MCP 及实时工具/健康状态 | `agent_id`、`session_id` |
| `POST` | `/workspace/mcp` | 向工作区添加 MCP | `agent_id`、`session_id` + `MCPClient` |
| `POST` | `/workspace/mcp/from-library` | 从用户库加入 MCP | `agent_id`、`session_id` + `{ "mcp_ids": [] }` |
| `DELETE` | `/workspace/mcp/{mcp_name}` | 按名称移除 MCP | `agent_id`、`session_id` |
| `GET` | `/workspace/skill` | 列出工作区技能 | `agent_id`、`session_id` |
| `POST` | `/workspace/skill/upload` | 上传并安装技能 | `agent_id`、`session_id` + multipart：`manifest`（JSON 字符串）、`files`（文件数组） |
| `POST` | `/workspace/skill/from-library` | 从用户库加入技能 | `agent_id`、`session_id` + `{ "skill_ids": [] }` |
| `DELETE` | `/workspace/skill/{skill_name}` | 按名称移除技能 | `agent_id`、`session_id` |

`MCPClientStatus` 在 `MCPClient` 基础上增加：

```json
{
  "is_healthy": true,
  "tools": [
    { "name": "read_file", "description": "...", "input_schema": {}, "read_only": true, "enabled": true }
  ],
  "error": null
}
```

从库添加的响应：

```json
{
  "added": ["filesystem"],
  "failed": { "other-mcp": "原因" }
}
```

#### 文件浏览与下载

| 方法 | 路径 | 说明 | 查询参数 |
|---|---|---|---|
| `GET` | `/workspace/directories` | 列出目录一层 | `agent_id`、`session_id`、`path`（默认根） |
| `GET` | `/workspace/status` | 工作区路径与 git 状态 | `agent_id`、`session_id` |
| `POST` | `/workspace/files/download-token` | 生成一次性下载令牌 | `agent_id`、`session_id`、`path` |
| `GET` | `/workspace/files` | 读取/下载文件 | `agent_id`、`session_id`、`path`、`download`、`token` |

目录列表响应：

```json
{
  "path": "/workspace/project",
  "entries": [
    { "name": "src", "is_dir": true, "size_bytes": null, "updated_at": 1765000000 },
    { "name": "README.md", "is_dir": false, "size_bytes": 1024, "updated_at": 1765000000 }
  ]
}
```

工作区状态响应：

```json
{
  "workdir": "/workspace",
  "cwd": "/workspace/project",
  "git": {
    "branch": "main",
    "head": "<full sha>",
    "ahead": 1,
    "behind": 0,
    "insertions": 10,
    "deletions": 2,
    "staged": 1,
    "unstaged": 2,
    "untracked": 3,
    "conflicted": 0
  }
}
```

- `git` 为 `null` 表示不是仓库、git 不可用或命令超时，不是错误。
- 下载令牌响应：`{ "token": "...", "expires_at": 1765003600 }`。
- 浏览器直接下载时使用 `GET /workspace/files?...&token=<token>`，无需 `Authorization` 头；令牌只对指定路径有效。

---

### 5.17 知识库 `/knowledge_bases`

知识库支持创建、文档上传、索引状态轮询、分块浏览和相似度检索。

#### 元数据与配置

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/knowledge_bases/embedding_models` | 与维度策略兼容的嵌入模型（按凭据分组） |
| `GET` | `/knowledge_bases/chunkers` | 可用分块器及其参数 Schema |
| `GET` | `/knowledge_bases/middleware/parameters_schema` | RAG 中间件可调参数的 JSON Schema |
| `GET` | `/knowledge_bases/supported_content_types` | 解析器支持的 MIME 与扩展名 |

#### 知识库 CRUD

| 方法 | 路径 | 说明 |
|---|---|---|
| `POST` | `/knowledge_bases/` | 创建知识库 |
| `GET` | `/knowledge_bases/` | 列出我的知识库（`id`、`name`、`page`、`page_size`、`orderby`、`desc`） |
| `PATCH` | `/knowledge_bases/{knowledge_base_id}` | 更新名称/描述等可变字段 |
| `DELETE` | `/knowledge_bases/{knowledge_base_id}` | 删除知识库（`204`） |

创建请求：

```json
{
  "name": "产品手册",
  "description": "内部产品文档",
  "embedding_model_config": {
    "type": "openai_embedding",
    "credential_id": "<credential_id>",
    "model": "text-embedding-3-small",
    "dimensions": 1536,
    "parameters": {}
  },
  "chunker_config": {
    "type": "approx_token",
    "parameters": { "chunk_size": 512, "overlap": 64 }
  }
}
```

- `embedding_model_config` 创建后不可更改。
- `chunker_config` 创建时固定；省略则使用第一个可用分块器的默认参数。
- 成功 `201` `{ "knowledge_base_id": "<id>" }`。

知识库视图：

```json
{
  "id": "<kb_id>",
  "name": "产品手册",
  "description": "...",
  "embedding_model_config": { "...": "..." },
  "chunker_config": { "...": "..." },
  "created_at": "...",
  "updated_at": "...",
  "editable": true,
  "document_count": 12,
  "chunk_count": 340,
  "credential_name": "OpenAI 主账号",
  "status_counts": {
    "pending": 0, "parsing": 0, "chunking": 0, "indexing": 1, "ready": 11, "error": 0
  }
}
```

列表响应：`{ "knowledge_bases": [...], "total": 12, "page": 1, "page_size": 30 }`。

#### 文档

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/knowledge_bases/{knowledge_base_id}/documents` | 文档列表（`id`、`keywords`、`status`、`page`、`page_size`、`orderby`、`desc`） |
| `POST` | `/knowledge_bases/{knowledge_base_id}/documents` | 上传文档（multipart：`file` 必填，`content_type` 可选） |
| `GET` | `/knowledge_bases/{knowledge_base_id}/documents/status` | 批量查询状态（`ids` 逗号分隔，必填） |
| `DELETE` | `/knowledge_bases/{knowledge_base_id}/documents/{document_id}` | 删除文档及其分块（`204`） |
| `GET` | `/knowledge_bases/{knowledge_base_id}/documents/{document_id}` | 下载/预览原始文件（`download`、`token`） |
| `GET` | `/knowledge_bases/{knowledge_base_id}/documents/{document_id}/chunks` | 分块分页浏览（`page`、`page_size`） |
| `POST` | `/knowledge_bases/{knowledge_base_id}/documents/{document_id}/download_token` | 生成浏览器下载令牌 |

上传响应：

```json
{
  "document_id": "<document_id>",
  "filename": "manual.pdf",
  "status": "pending"
}
```

文档状态：`pending` → `parsing` → `chunking` → `indexing` → `ready`，失败为 `error`。

文档视图：

```json
{
  "id": "<document_id>",
  "filename": "manual.pdf",
  "size": 204800,
  "content_type": "application/pdf",
  "status": "ready",
  "error": null,
  "chunk_count": 42,
  "created_at": "...",
  "updated_at": "..."
}
```

#### 检索

`POST /knowledge_bases/{knowledge_base_id}/search`

```json
{
  "query": "如何重置密码？",
  "top_k": 5
}
```

- `top_k`：1–50，默认 `5`。
- 响应：

```json
{
  "results": [
    {
      "score": 0.87,
      "document_id": "<document_id>",
      "chunk": {
        "content": { "type": "text", "text": "..." },
        "source": "manual.pdf",
        "chunk_index": 3,
        "total_chunks": 42,
        "metadata": {}
      }
    }
  ],
  "total": 1
}
```

---

### 5.18 定时任务 `/schedule`

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/schedule/` | 列出我的定时任务 |
| `POST` | `/schedule/` | 创建定时任务 |
| `PATCH` | `/schedule/{schedule_id}` | 部分更新 |
| `DELETE` | `/schedule/{schedule_id}` | 删除（`204`） |
| `GET` | `/schedule/{schedule_id}/sessions` | 列出该任务触发的执行会话 |

创建请求：

```json
{
  "name": "每日报表",
  "description": "每天 9 点生成日报",
  "cron_expression": "0 9 * * *",
  "timezone": "Asia/Shanghai",
  "started_at": "2026-12-11T00:00:00+08:00",
  "ended_at": null,
  "agent_id": "<agent_id>",
  "chat_model_config": {
    "type": "openai_chat",
    "credential_id": "<credential_id>",
    "model": "gpt-4o",
    "model_class": "",
    "parameters": {}
  },
  "enabled": true,
  "stateful": false,
  "permission_mode": "dont_ask"
}
```

- `cron_expression`：标准 5 段 cron。
- `timezone`：IANA 名称，默认 `UTC`（记录默认 `Asia/Shanghai` 由内核决定，创建时建议显式传）。
- `started_at` / `ended_at` 必须带时区偏移；`ended_at` 为 `null` 表示无结束边界。
- `stateful=true` 时连续执行共享同一会话上下文。
- 成功 `201` `{ "schedule_id": "<id>" }`。

任务记录：

```json
{
  "id": "<schedule_id>",
  "user_id": "<user_id>",
  "agent_id": "<agent_id>",
  "data": {
    "name": "每日报表",
    "description": "...",
    "enabled": true,
    "timezone": "Asia/Shanghai",
    "cron_expression": "0 9 * * *",
    "started_at": "...",
    "ended_at": null,
    "chat_model_config": { "...": "..." },
    "stateful": false,
    "permission_mode": "dont_ask",
    "source": "USER",
    "source_session_id": ""
  },
  "created_at": "...",
  "updated_at": "..."
}
```

执行会话响应：`{ "sessions": [SessionRecord], "total": 1 }`。

---

### 5.19 SOP `/sop`

SOP（标准作业程序）由若干有序步骤组成，每步可指定执行者与审核者。

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/sop/schema` | `SOPData` 的 JSON Schema |
| `GET` | `/sop/` | 列出我的流程 |
| `POST` | `/sop/` | 创建流程 |
| `GET` | `/sop/{sop_id}` | 读取流程 |
| `PATCH` | `/sop/{sop_id}` | 替换流程内容（已有运行保留启动时的副本） |
| `DELETE` | `/sop/{sop_id}` | 删除流程及其运行与会话 |
| `POST` | `/sop/{sop_id}/runs` | 启动一次运行 |
| `GET` | `/sop/runs` | 列出运行（`sop_id`、`phase` 可选） |
| `GET` | `/sop/runs/{sop_run_id}` | 读取运行 |
| `DELETE` | `/sop/runs/{sop_run_id}` | 删除运行及其会话 |
| `POST` | `/sop/runs/{sop_run_id}/verdict` | 人工审核某一步 |

创建流程：

```json
{
  "data": {
    "name": "发布检查",
    "description": "发布前的标准检查流程",
    "steps": [
      {
        "version": "v1",
        "subject": "运行测试",
        "description": "执行全部单元测试并报告结果",
        "executor": { "...": "SOPAgentRef" },
        "verifier": null,
        "max_attempts": 3
      }
    ],
    "workspace_grain": "run",
    "session_settings": {}
  }
}
```

启动运行：

```json
{
  "inputs": [
    { "name": "user", "role": "user", "content": [{ "type": "text", "text": "开始检查" }] }
  ]
}
```

人工裁决：

```json
{
  "step_index": 0,
  "passed": true,
  "message": ""
}
```

- `step_index` 从 0 开始。
- `passed=false` 时 `message` 会原样交给执行者。
- 运行阶段 `phase` 取值见 `SOPPhase`（如 `pending`、`running`、`completed` 等）。

---

### 5.20 语音 `/voice-profile` `/asr` `/realtime`

#### 语音档案 `/voice-profile`

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/voice-profile/available-engines` | 当前用户凭据可用的 TTS 引擎 |
| `GET` | `/voice-profile/` | 列出语音档案 |
| `POST` | `/voice-profile/` | 创建语音档案 |
| `GET` | `/voice-profile/{profile_id}` | 详情 |
| `PATCH` | `/voice-profile/{profile_id}` | 更新 |
| `DELETE` | `/voice-profile/{profile_id}` | 删除（`204`） |
| `POST` | `/voice-profile/openai-consent` | 上传 OpenAI 声音克隆授权录音 |
| `POST` | `/voice-profile/clone` | 使用 OpenAI / DashScope 克隆声音 |

创建请求示例：

```json
{
  "data": {
    "name": "我的声音",
    "engine": "openai_tts",
    "model": "gpt-4o-mini-tts",
    "credential_id": "<credential_id>",
    "voice": "alloy",
    "metadata": {}
  }
}
```

- `engine` 可选：`cosyvoice`、`dashscope_tts`、`openai_tts`、`gemini_tts`。
- `name` 必填；其余字段可空。
- 成功 `201`，返回创建结果（`CreateVoiceProfileResponse`）。

克隆请求与响应字段见 `CloneVoiceRequest` / `CloneVoiceResponse`。

#### 语音识别 `/asr`

| 方法 | 路径 | 说明 |
|---|---|---|
| `POST` | `/asr/transcriptions` | 上传完整录音转写（multipart：`file`、`credential_id`、`model` 必填，`parameters` 为 JSON 字符串） |
| `POST` | `/asr/realtime/token` | 申请短时实时 ASR WebSocket 令牌 |

实时令牌请求：

```json
{
  "credential_id": "<credential_id>",
  "model": "paraformer-realtime-v2"
}
```

响应包含 WebSocket 地址与令牌，用于浏览器直接建立实时转写连接。

#### 实时语音 `/realtime`

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/realtime/models` | 某凭据类型支持的实时模型（`provider`） |
| `GET` | `/realtime/config` | 浏览器 WebRTC ICE 配置 |
| `POST` | `/realtime/sessions/{session_id}/offer` | 用 WebRTC offer 协商实时会话 |

- `GET /realtime/config` 返回 `ice_servers` 等浏览器协商参数。
- `POST .../offer` 请求体：

```json
{
  "agent_id": "<agent_id>",
  "sdp": "<浏览器 SDP offer>",
  "type": "offer"
}
```

  响应返回 answer SDP（`RealtimeOfferResponse`）。

---

### 5.21 渠道 `/channels`

用于把智能体接入飞书等外部渠道。

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/channels/types` | 支持的渠道类型及其配置 Schema |
| `GET` | `/channels/` | 我创建的渠道 |
| `POST` | `/channels/` | 创建渠道 |
| `GET` | `/channels/{channel_id}` | 详情 |
| `PATCH` | `/channels/{channel_id}` | 更新 |
| `DELETE` | `/channels/{channel_id}` | 删除 |
| `POST` | `/channels/{channel_id}/enable` | 启用 |
| `POST` | `/channels/{channel_id}/disable` | 禁用 |
| `GET` | `/channels/{channel_id}/status` | 连接状态 |
| `GET` | `/channels/{channel_id}/sessions` | 渠道会话 |
| `GET` | `/channels/{channel_id}/chat_ids` | 可用会话/群 ID |
| `POST` | `/channels/bindings` | 发起凭据绑定 |
| `GET` | `/channels/bindings/{binding_id}` | 轮询绑定状态 |
| `POST` | `/channels/bindings/{binding_id}/cancel` | 取消绑定 |

创建渠道：

```json
{
  "channel_type": "feishu",
  "name": "客服群机器人",
  "credentials": {
    "app_id": "...",
    "app_secret": "..."
  },
  "credential_binding_id": null,
  "platform_config": {},
  "routing": { "...": "RoutingConfig" },
  "session": { "...": "SessionSettings" },
  "enabled": true
}
```

- `channel_type`、`routing`、`session` 必填。
- `credentials` 与 `credential_binding_id` 二选一：直接提供凭据，或引用已完成的绑定会话。
- 渠道凭据在响应中不会回显。
- 绑定流程：先 `POST /channels/bindings` 获取需要运营人员批准的 URL，再轮询 `GET /channels/bindings/{id}`，完成后用返回结果创建渠道。

> 本部署的 `create_app` 关闭了 `channel_worker`，渠道消息的后台处理不会在本进程运行；接口仍可用于配置管理。

---

### 5.22 后台任务 `/background-tasks`

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/background-tasks` | 列出当前用户可见的后台任务（`session_id` 可选） |
| `GET` | `/background-tasks/{task_id}` | 查询单个任务 |

响应：

```json
{
  "tasks": [
    {
      "task_id": "<task_id>",
      "session_id": "<session_id>",
      "agent_id": "<agent_id>",
      "tool_name": "run_shell",
      "summary": "...",
      "status": "running",
      "started_at": "...",
      "execution_started_at": "...",
      "completed_at": null,
      "error_summary": null
    }
  ],
  "total": 1
}
```

任务状态 `TaskStatus`：`running`、`completed`、`failed`、`cancelled`。

---

### 5.23 健康检查 `/health`

#### `GET /health`

- 认证：公开（中间件会注入内部用户 `health`）
- 响应：

```json
{
  "status": "ok",
  "version": "2.0.12",
  "components": {
    "storage": "ok",
    "message_bus": "ok",
    "workspace_manager": "ok",
    "knowledge_base_manager": "disabled"
  }
}
```

- `version` 为 AgentScope 内核版本（当前 `2.0.12`）。
- `status`：`ok` / `not_ready`。
- 组件状态：`ok` / `not_ready` / `disabled`（未启用的可选能力）。
- `components` 的具体键随部署配置变化，以上仅为示例。

---

## 6. SSE 事件参考

`GET /sessions/{session_id}/stream` 返回的每一帧：

```text
data: <JSON>\n\n
```

JSON 是一个 AgentEvent，公共字段：

| 字段 | 类型 | 说明 |
|---|---|---|
| `type` | string | 事件类型 |
| `id` | string | 事件 ID |
| `created_at` | string | ISO 8601 时间 |
| `metadata` | object | 可选元数据 |

### 6.1 事件类型

| `type` | 说明 | 关键字段 |
|---|---|---|
| `REPLY_START` | 一次回复开始 | `session_id`、`reply_id`、`name`、`role` |
| `REPLY_END` | 一次回复结束 | `session_id`、`reply_id`、`finished_reason`、`error` |
| `MODEL_CALL_START` | 模型调用开始 | `reply_id`、`model_name` |
| `MODEL_CALL_END` | 模型调用结束 | `reply_id`、`input_tokens`、`output_tokens`、`cache_input_tokens`、`cache_creation_input_tokens`、`finished_reason` |
| `TEXT_BLOCK_START` | 文本块开始 | `reply_id`、`block_id` |
| `TEXT_BLOCK_DELTA` | 文本增量 | `reply_id`、`block_id`、`delta` |
| `TEXT_BLOCK_END` | 文本块结束 | `reply_id`、`block_id`、`text`（可选最终文本） |
| `THINKING_BLOCK_START` | 思考块开始 | `reply_id`、`block_id` |
| `THINKING_BLOCK_DELTA` | 思考增量 | `reply_id`、`block_id`、`delta` |
| `THINKING_BLOCK_END` | 思考块结束 | `reply_id`、`block_id` |
| `DATA_BLOCK_START` | 二进制块开始 | `reply_id`、`block_id`、`media_type`、`name` |
| `DATA_BLOCK_DELTA` | 二进制增量 | `reply_id`、`block_id`、`media_type`、`data` 或 `url` |
| `DATA_BLOCK_END` | 二进制块结束 | `reply_id`、`block_id` |
| `HINT_BLOCK` | 一次性提示块 | `reply_id`、`block_id`、`source`、`hint` |
| `TOOL_CALL_START` | 工具调用开始 | `reply_id`、`tool_call_id`、`tool_call_name` |
| `TOOL_CALL_DELTA` | 工具参数增量（JSON 片段） | `reply_id`、`tool_call_id`、`delta` |
| `TOOL_CALL_END` | 工具调用参数结束 | `reply_id`、`tool_call_id` |
| `TOOL_RESULT_START` | 工具结果开始 | `reply_id`、`tool_call_id`、`tool_call_name` |
| `TOOL_RESULT_TEXT_DELTA` | 工具文本结果增量 | `reply_id`、`tool_call_id`、`delta` |
| `TOOL_RESULT_DATA_DELTA` | 工具二进制结果增量 | `reply_id`、`tool_call_id`、`block_id`、`media_type`、`data`/`url` |
| `TOOL_RESULT_END` | 工具结果结束 | `reply_id`、`tool_call_id`、`state`、`metadata` |
| `REQUIRE_USER_CONFIRM` | 等待用户确认工具调用（HITL） | `reply_id`、`tool_calls` |
| `REQUIRE_EXTERNAL_EXECUTION` | 等待外部执行器结果 | `reply_id`、`tool_calls` |
| `USER_CONFIRM_RESULT` | 用户确认结果（通常由客户端回传） | `reply_id`、`confirm_results` |
| `USER_INTERRUPT` | 用户中断停靠中的回复 | `reply_id` |
| `EXTERNAL_EXECUTION_RESULT` | 外部执行结果 | `reply_id`、`execution_results` |
| `EXCEED_MAX_ITERS` | 已废弃，改看 `REPLY_END.finished_reason` | `reply_id`、`name` |
| `CUSTOM` | 服务层自定义通知 | `name`、`value` 等 |

### 6.2 HITL 交互

1. 服务端发出 `REQUIRE_USER_CONFIRM`，携带待确认的 `tool_calls`。
2. 客户端构造 `UserConfirmResultEvent` 作为 `POST /chat/` 的 `input`：

```json
{
  "type": "USER_CONFIRM_RESULT",
  "reply_id": "<reply_id>",
  "confirm_results": [
    {
      "confirmed": true,
      "tool_call": { "...": "ToolCallBlock" },
      "rules": null
    }
  ]
}
```

3. 服务端继续执行并继续通过 SSE 推送。

外部执行同理：收到 `REQUIRE_EXTERNAL_EXECUTION` 后，把结果以 `ExternalExecutionResultEvent` 回传。

### 6.3 断线恢复

```text
GET /sessions/{id}/messages          → 取 messages + event_cursor
GET /sessions/{id}/stream?after=<event_cursor>
```

- 消息接口返回的 `event_cursor` 是已持久化的检查点。
- 携带 `after` 订阅时，服务端只回放该游标之后的事件。

---

## 7. 关键数据模型

### 7.1 用户

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | string | 用户 ID |
| `username` | string | 登录名，唯一 |
| `password_hash` | string | bcrypt（不返回） |
| `display_name` | string | 显示名 |
| `role` | `admin` / `user` | 角色 |
| `status` | `active` / `disabled` | 状态 |
| `last_login_at` | datetime? | 最后登录 |
| `created_at` / `updated_at` | datetime | |

### 7.2 Msg 与内容块

`Msg`：

| 字段 | 类型 | 说明 |
|---|---|---|
| `name` | string | 发送者名称 |
| `role` | `user` / `assistant` / `system` | 角色 |
| `content` | Block[] | 内容块数组 |
| `id` | string | 消息 ID |
| `metadata` | object | 元数据 |
| `created_at` | string | 创建时间 |
| `usage` | Usage? | token 用量 |
| `finished_at` | string? | 完成时间 |
| `finished_reason` | enum? | 完成原因 |
| `structured_output` | object? | 结构化输出 |
| `error` | ErrorInfo? | 错误 |

内容块：

| `type` | 关键字段 |
|---|---|
| `text` | `text` |
| `thinking` | `thinking`（可能包含 `redacted_thinking_data`） |
| `hint` | `hint`（string 或 `TextBlock`/`DataBlock` 数组）、`source` |
| `tool_call` | `id`、`name`、`input`（JSON 字符串）、`state`、`suggested_rules` |
| `tool_result` | `id`、`name`、`output`（string 或块数组）、`state`、`metadata` |
| `data` | `source`（`{type:"base64",...}` 或 `{type:"url",...}`）、`name` |

### 7.3 SessionConfig / SessionRecord

`SessionConfig`：

| 字段 | 类型 | 说明 |
|---|---|---|
| `workspace_id` | string | 工作区 ID |
| `name` | string | 会话名 |
| `naming` | `{auto: bool}` | 是否允许服务端自动生成标题 |
| `cwd` | string? | 会话工作目录，绝对路径或相对工作区根；`null` 表示根 |
| `chat_model_config` | ChatModelConfig? | 主模型 |
| `fallback_chat_model_config` | ChatModelConfig? | 备用模型 |
| `tts_model_config` | TTSModelConfig? | TTS |
| `asr_model_config` | ASRModelConfig? | ASR |
| `realtime_model_config` | RealtimeModelConfig? | 实时语音 |
| `knowledge_config` | SessionKnowledgeConfig? | 知识库与 RAG 参数 |

`SessionRecord`：

| 字段 | 类型 |
|---|---|
| `id` | string |
| `user_id` | string |
| `agent_id` | string |
| `origin` | UserOrigin / ScheduleOrigin / ChannelOrigin / TeamOrigin / SOPOrigin |
| `team_id` | string? |
| `config` | SessionConfig |
| `state` | AgentState |
| `created_at` / `updated_at` | string |

### 7.4 AgentPreset

| 字段 | 类型 | 说明 |
|---|---|---|
| `chat_model_config` | ChatModelConfig? | 主模型 |
| `fallback_chat_model_config` | ChatModelConfig? | 备用模型 |
| `tts_model_config` | TTSModelConfig? | TTS |
| `asr_model_config` | ASRModelConfig? | ASR |
| `realtime_model_config` | RealtimeModelConfig? | 实时语音 |
| `knowledge_config` | SessionKnowledgeConfig? | 知识库 |
| `permission_mode` | enum | `default`、`accept_edits`、`explore`、`bypass`、`dont_ask` |
| `mcps` | MCPClient[] | MCP 列表 |
| `mcp_market_refs` | map[string,string] | 本地 MCP 名 → 市场条目 ID |
| `skills` | PresetSkill[] | 技能列表 |

`PresetSkill`：

| 字段 | 类型 | 说明 |
|---|---|---|
| `name` | string | 技能名 |
| `source` | `hub` / `upload` / `market` | 来源 |
| `hub_id` | string | Hub ID |
| `card_id` | string | 卡片 ID |
| `version` | string? | 版本 |
| `market_id` | string | 市场条目 ID |
| `archive_path` | string | 相对 `data_dir` 的归档路径 |
| `fmt` | `zip` / `tar` / `tar.gz` | 归档格式 |

### 7.5 ChatModelConfig

| 字段 | 类型 | 说明 |
|---|---|---|
| `type` | string | 凭据/模型提供方类型 |
| `credential_id` | string | 凭据 ID |
| `model` | string | 模型名 |
| `model_class` | string | 模型实现类，默认空 |
| `parameters` | object | 模型参数 |

### 7.6 MCPClient

| 字段 | 类型 | 说明 |
|---|---|---|
| `name` | string | MCP 名称 |
| `is_stateful` | bool | 是否需要显式连接 |
| `mcp_config` | StdioMCPConfig / HttpMCPConfig | 服务配置 |
| `enable_tools` | string[]? | 只启用这些工具 |
| `disable_tools` | string[]? | 禁用这些工具 |
| `execution_timeout` | number? | 调用超时 |
| `stream_progress` | bool | 是否流式返回进度 |

`StdioMCPConfig` 常用字段：`type="stdio"`、`command`、`args`、`env`。
`HttpMCPConfig` 常用字段：`type="http"`、`url`、`headers`。

### 7.7 知识库

`KnowledgeBaseView`：

| 字段 | 类型 |
|---|---|
| `id` | string |
| `name` | string |
| `description` | string |
| `embedding_model_config` | EmbeddingModelConfig |
| `chunker_config` | ChunkerConfig? |
| `created_at` / `updated_at` | string |
| `editable` | bool |
| `document_count` | int |
| `chunk_count` | int |
| `credential_name` | string? |
| `status_counts` | `{pending, parsing, chunking, indexing, ready, error}` |

`EmbeddingModelConfig`：`type`、`credential_id`、`model`、`dimensions`、`parameters`。

`ChunkerConfig`：`type`、`parameters`。

`KnowledgeDocumentView`：`id`、`filename`、`size`、`content_type`、`status`、`error`、`chunk_count`、`created_at`、`updated_at`。

`Chunk`：`content`（`TextBlock`/`DataBlock`）、`source`、`chunk_index`、`total_chunks`、`metadata`。

### 7.8 WorkspaceStatus

见 [5.16](#516-工作区-workspace)。`git` 为 `null` 或 `GitStatus`。

`GitStatus` 字段：`branch`、`head`、`ahead`、`behind`、`insertions`、`deletions`、`staged`、`unstaged`、`untracked`、`conflicted`。

### 7.9 市场条目

`MarketMCP`：`id`、`name`、`description`、`config`（MCPClient）、`source`、`hub_id`、`card_id`、`version`、`created_at`。

`MarketSkill`：`id`、`name`、`description`、`fmt`、`source`、`hub_id`、`card_id`、`version`、`created_at`；详情额外带 `archive_size`。

---

## 8. 错误码与状态码

| 状态码 | 含义 | 典型场景 |
|---|---|---|
| `200` | 成功 | 查询、更新 |
| `201` | 已创建 | 创建用户、会话、知识库、市场条目 |
| `202` | 已接受 | 中断会话 |
| `204` | 成功无内容 | 删除、改密、重置密码 |
| `400` | 请求不合法 | 名称为空、原密码错误、归档无 `SKILL.md`、路径非法 |
| `401` | 未认证 | 缺少/无效 JWT、用户被禁用 |
| `403` | 无权限 | 非管理员写操作、用户改会话配置、访问工作区外文件 |
| `404` | 不存在 | 用户/智能体/会话/知识库/MCP/技能不存在 |
| `409` | 冲突 | 用户名/MCP/技能重名、空间仍有会话或文件、队列项已开始 |
| `422` | 参数校验失败 | FastAPI/Pydantic 校验 |
| `429` | 请求过多 | 聊天队列配额已满 |
| `503` | 服务暂不可用 | 队列变更繁忙 |

常见 `detail` 文案：

```text
Not authenticated.
Admin only.
用户名或密码错误
账号已禁用
原密码错误
智能体不存在
空间不存在
空间下还有会话，请先删除会话。
空间下还有文件，请先清理文件。
智能体尚未配置默认模型，请联系管理员。
智能体配置引用的凭据已不存在：<id>
MCP 名称已存在：<name>
技能名称已存在：<name>
技能压缩包中没有 SKILL.md。
用户不能修改智能体配置。
用户不能指定工作空间。
不能访问工作区外的文件。
会话不存在
```

---

## 9. 审计事件

审计日志可通过 `GET /api/admin/audit-logs` 查询，也可通过 `GET /api/admin/traces/sessions/{id}/operations` 按会话查看。

| `action` | 触发点 | 关键 `detail` |
|---|---|---|
| `login` | 登录成功 | — |
| `login_failed` | 登录失败 | — |
| `user.create` | 创建用户 | `username`、`role` |
| `user.update` | 更新用户 | 变更字段 |
| `user.reset_password` | 重置密码 | — |
| `user.delete` | 删除用户 | `username`、`role` |
| `agent.assign` | 替换用户智能体分配 | `agents` |
| `session.create` | 创建会话 | `agent_id`、`workspace_id` |
| `session.delete` | 删除会话 | `agent_id` |
| `chat.submit` | 提交聊天 | `agent_id` |
| `space.create` | 创建空间 | `agent_id`、`name` |
| `space.rename` | 重命名空间 | `agent_id`、`name` |
| `space.delete` | 删除空间 | `agent_id`、`name` |
| `file.write` | 写工作区文件 | `agent_id`、`path` |
| `skill.upload` | 工作区上传技能 | `agent_id` |
| `skill.delete` | 工作区删除技能 | `agent_id`、技能名 |
| `mcp.add` | 工作区添加 MCP | `agent_id` |
| `mcp.remove` | 工作区移除 MCP | `agent_id`、MCP 名 |
| `agent.create` / `agent.update` / `agent.delete` | 智能体配置写操作 | — |
| `credential.create` / `credential.update` / `credential.delete` | 凭据写操作 | — |
| `model.create` / `model.update` / `model.delete` | 模型配置写操作 | — |
| `market.mcp.update` | 更新市场 MCP | `name` |
| `market.mcp.sync` | 同步市场 MCP | `updated_agents`、`updated_mcps` |
| `market.skill.update` | 更新市场技能 | `name` |
| `market.skill.reupload` | 重新上传市场技能 | `fmt` |
| `market.skill.sync` | 同步市场技能 | `updated_agents`、`updated_skills` |
| `trace.view` | 管理员查看追踪消息 | `target_user_id`、`agent_id`、`source`、`before`、`limit` |

> 自动审计只在响应状态码为 `2xx` 时写入。

---

## 10. 附录

### 10.1 获取 OpenAPI 规范

```bash
# 在线
curl -s http://localhost:8000/openapi.json -o openapi.json

# 本地生成（不启动服务）
cd backend
.venv/Scripts/python.exe -c "
from agent_platform.app.config import Settings
from agent_platform.app.runtime import build_app
app = build_app(Settings(_env_file=None, redis_url='', sandbox_backend='local'))
print(len(app.openapi()['paths']))
"
```

### 10.2 认证与权限速查

```text
公开：/health、/api/auth/login、/docs、/redoc、/openapi.json
用户：所有已认证 GET；/chat/**；自己的会话/空间/工作区
管理员：/api/admin/**；/agent、/credential、/model、/mcp、/skill、/hub、
        /voice-profile、/knowledge_bases、/workspace/{mcp,skill} 的写操作
```

### 10.3 常用环境变量

| 变量 | 默认 | 影响 |
|---|---|---|
| `DATABASE_URL` | `sqlite+aiosqlite:///./data/platform.db` | 数据库 |
| `JWT_SECRET` | `dev-secret-change-me` | 令牌签名 |
| `JWT_EXPIRE_MINUTES` | `10080` | 令牌有效期 |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | `admin` / `admin123` | 初始管理员 |
| `CORS_ORIGINS` | `http://localhost:5173,http://localhost:5174` | 允许的前端来源 |
| `DATA_DIR` | `./data` | 数据目录（知识库、市场技能等） |
| `WORKSPACE_DIR` | `./data/workspaces` | 工作区根目录 |
| `REDIS_URL` | 空 | 消息总线；为空时使用进程内总线 |
| `SANDBOX_BACKEND` | `local` | `local` / `opensandbox` |
| `SANDBOX_ISOLATION` | `per_user` | `per_session` / `per_user` |
| `LANGFUSE_ENABLED` | `false` | 是否启用 Langfuse 追踪 |
| `CONVERSATION_ARCHIVE_RETENTION_DAYS` | `90` | 归档会话保留天数，`0` 表示不清理 |

### 10.4 注意事项

1. **不要发送 `x-user-id`**：它由认证中间件注入并覆盖。
2. **SSE 需要禁用代理缓冲**：仓库内的 nginx 配置已设置 `proxy_buffering off` 和长超时。
3. **上传体积**：nginx 配置允许最大 `100m` 请求体。
4. **普通用户不要调用 `POST /sessions/`**：应使用 `POST /api/agents/{agent_id}/sessions`，否则无法指定工作区且可能绕过预设。
5. **时间字段**：平台数据库存 naive UTC；展示时按前端本地时区处理。
6. **市场同步**：市场条目更新后，已绑定智能体不会自动更新，需要调用 `POST /api/admin/market/{mcps|skills}/{id}/sync`。
7. **归档保留**：会话删除后进入追踪归档；超过 `CONVERSATION_ARCHIVE_RETENTION_DAYS` 会被后台任务清理。

---

*文档结束。若接口有新增或变更，以 `GET /openapi.json` 生成的规范为准。*
