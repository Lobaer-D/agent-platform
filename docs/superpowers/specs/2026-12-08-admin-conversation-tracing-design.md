# 管理端对话追踪设计

- 日期：2026-12-08
- 状态：已确认，待实现
- 相关模块：`backend/`、`admin-web/`、`docker-compose.yml`

## 1. 背景与目标

平台目前的审计日志只记录接口级事件（登录、`chat.submit`、用户/智能体变更），管理员无法回答：

- 某个用户在一次对话里让智能体执行了哪些操作？
- 每次工具调用（Bash、文件读写、MCP、Skill）的输入、输出、状态、耗时是什么？
- 对话完整内容是什么？失败发生在哪一步？
- 用户删除会话后，是否还能追溯？

AgentScope 已经把完整对话写入 `messages` 表：每条消息 `payload` 是一个完整的 `Msg`，包含 `text`、`thinking`、`tool_call`、`tool_result`、`data` 内容块，块上有 `state`、`created_at`、`finished_at`；消息上有 `usage`（`input_tokens` / `output_tokens` / 缓存 token）、`finished_reason`、`error`。因此本项目**不需要重新采集对话内容**，重点是：

1. 给管理端提供跨用户、按会话的查询与展示；
2. 在用户删除前归档，保证可追溯；
3. 把平台侧操作关联到会话时间线；
4. 可选接入 Langfuse，提供 LLM 链路级可观测能力。

### 成功标准

- 管理员在管理端选中用户和智能体后，能看到该用户的全部会话（在线 + 已归档）。
- 打开会话能看到完整对话、每次工具调用的名称/参数/输出/状态/耗时、token 用量和失败统计。
- 用户删除会话后，管理员仍能在保留期内查看；保留期可配置。
- 平台操作（登录、建会话、上传/删除文件、空间操作、配置变更）能按会话或时间关联展示。
- 管理员查看对话内容的行为本身写入审计日志。
- `LANGFUSE_ENABLED=false` 时，部署、依赖和运行时行为与当前完全一致。

## 2. 需求

### 功能需求

| 编号 | 需求 |
| --- | --- |
| F1 | 管理端新增「对话追踪」页面，仅管理员可访问 |
| F2 | 支持按用户、智能体、时间范围筛选会话，区分在线/已归档 |
| F3 | 会话详情展示完整消息（文本、thinking、工具调用与结果、附件占位） |
| F4 | 工具调用与结果按 `tool_call.id` 配对，展示状态、耗时、失败原因 |
| F5 | 会话概览展示消息数、工具调用数、失败数、token 用量、起止时间、模型 |
| F6 | 用户删除会话或单条消息时，先归档再删除；归档失败不得静默删除 |
| F7 | 已归档记录按配置的保留期自动清理 |
| F8 | 平台操作按 `session_id` 精确关联；无法精确关联时按用户 + 时间窗口展示并标注 |
| F9 | 管理员每次拉取对话内容写 `trace.view` 审计 |
| F10 | `LANGFUSE_ENABLED=true` 时导出 OTel traces 到 Langfuse，并在详情页提供链路跳转 |
| F11 | Langfuse 默认关闭，且不成为核心功能的依赖 |

### 非功能需求

- 在线会话不复制消息，避免双倍存储。
- 管理端 API 全部分页，单页有上限。
- 归档失败、Langfuse 导出失败、保留期清理失败都不能影响正常聊天。
- 兼容现有 PostgreSQL / SQLite 部署。

## 3. 非目标（本期不做）

- 跨所有会话的消息全文检索（关键词搜索）。本期只按用户/智能体/时间/会话 id 检索。
- 附件（`data` 块）的下载与预览；本期显示类型/大小的占位。
- 对已归档数据的导出（CSV/JSON）功能。
- 对在线会话按保留期自动清理；在线会话仍归用户所有。
- 团队/子智能体跨 agent 的完整会话聚合（见第 14 节已知限制）。

## 4. 选型结论

**原生管理端为主，Langfuse 作为可选补充。**

- 对话内容、工具执行、token 用量都已经在 `messages` 表中，直接读取即可，管理端可以完全掌控展示、权限和保留策略。
- Langfuse 适合 LLM 调用链路、耗时和成本分析，但不是业务对话归档库，也不记录平台操作。把它作为主存储会受其删除策略、UI 和鉴权模型限制。
- AgentScope 2.0.12 自带 `TracingMiddleware`（OpenTelemetry GenAI 语义约定）。启用 Langfuse 只需配置 OTLP 导出并挂载中间件，无需修改模型调用代码。

被否决的方案：

- **以 Langfuse 为主、管理端嵌入其 UI**：平台操作无法自然融入；删除/保留策略不受控；核心功能被外部服务可用性绑架。
- **只读在线 `messages`、不归档**：用户删除后记录消失，不满足追溯要求。

## 5. 总体架构

```
用户端聊天
  └─ AgentScope 写入 sessions / messages（现有行为，不变）
  └─ LANGFUSE_ENABLED=true 时：OTel spans → Langfuse

管理端「对话追踪」
  ├─ 在线会话：AgentScope storage.list_sessions / list_messages
  ├─ 已删除会话：platform_trace_sessions / platform_trace_messages
  ├─ 平台操作：platform_audit_logs（新增 session_id 列）
  └─ Langfuse：返回按 session_id 过滤的跳转链接
```

数据流的关键约束：

- **在线数据不双写**，只在删除前快照。
- 归档表由平台自己的 SQLAlchemy 模型管理，不复用 AgentScope 私有表结构。
- 在线会话通过 AgentScope 公开 storage API 读取，避免依赖 `agentscope.app.storage._sql` 私有实现。

## 6. 数据模型

新增 Alembic 迁移，`down_revision = "a1b2c3d4e5f6"`，新 revision 例如 `b2c3d4e5f6a7`。模型定义放在 `backend/src/agent_platform/db/models.py`。

注意 `auto_create_tables=true` 时 `PlatformBase.metadata.create_all` **只创建缺失的表**，不会修改已存在的表。因此对升级前已有的数据库，`init_platform_schema` 会在 `create_all` 之后检查并补上 `platform_audit_logs.session_id` 列与 `ix_platform_audit_logs_session_id` 索引（幂等）；全新数据库仍由 `create_all` 一次建好。生产环境仍推荐 `RUN_MIGRATIONS=true`（Alembic）作为正式迁移路径。

### 6.1 `platform_trace_sessions`

| 列 | 类型 | 说明 |
| --- | --- | --- |
| `session_id` | `String(64)` PK | AgentScope 会话 id |
| `user_id` | `String(32)`，索引 | 会话所属平台用户 |
| `username_snapshot` | `String(64)` | 归档时的用户名 |
| `agent_id` | `String(255)`，索引 | 智能体 id |
| `agent_name` | `String(255)` | 归档时解析的智能体名 |
| `workspace_id` | `String(128)` | 空间/工作区 id |
| `name` | `String(255)` | 会话显示名 |
| `created_at` | `DateTime`，索引 | 会话创建时间 |
| `updated_at` | `DateTime` | 会话最后更新时间 |
| `deleted_at` | `DateTime`，索引 | 删除时间 |
| `deleted_by` | `String(32)`，可空 | 删除操作者用户 id（用户本人或管理员） |
| `deleted_by_username` | `String(64)` | 删除操作者用户名快照 |
| `message_count` | `Integer` | 归档时统计 |
| `tool_call_count` | `Integer` | 归档时统计 |
| `tool_error_count` | `Integer` | `error` / `denied` / `interrupted` 结果数 |
| `prompt_tokens` | `Integer` | `input_tokens` 合计 |
| `completion_tokens` | `Integer` | `output_tokens` 合计 |
| `total_tokens` | `Integer` | 两者之和 |
| `archived_at` | `DateTime`，索引 | 归档时间 |
| `retention_until` | `DateTime`，可空、索引 | `deleted_at + 保留期`；`0` 表示永久时为 `NULL` |

### 6.2 `platform_trace_messages`

| 列 | 类型 | 说明 |
| --- | --- | --- |
| `session_id` | `String(64)` PK | 所属会话 |
| `msg_id` | `String(64)` PK | 消息 id（会话内唯一） |
| `role` | `String(16)` | `user` / `assistant` / `system` |
| `name` | `String(255)` | 发送方名称 |
| `created_at` | `DateTime`，索引 | 消息时间 |
| `payload` | `JSON` | 完整 `Msg.model_dump(mode="json")` |
| `archived_at` | `DateTime` | 归档时间 |

索引：`(session_id, created_at)`。

### 6.3 `platform_audit_logs` 增列

新增 `session_id: String(64) | None`，可空、索引，用于把平台操作精确关联到会话。原有 `resource_type` / `resource_id` / `detail` 保留。

## 7. 删除时归档

### 7.1 组件

- `ArchiveStore`：只依赖平台 `async_sessionmaker`，负责归档表读写与统计。
- `ArchivingStorage(AsyncSQLAlchemyStorage)`：覆盖删除方法，先归档后删除。
- `msg_stats(payload)`：从消息 JSON 中提取工具调用数、失败数、token。

`runtime.py` 中把 `AsyncSQLAlchemyStorage(...)` 替换为 `ArchivingStorage(..., archive_store=ArchiveStore(session_factory))`。`session_factory` 在 storage 之前创建，依赖顺序可行。

### 7.2 `delete_session` 流程

```
delete_session(user_id, agent_id, session_id):
  1. record = await self.get_session(user_id, agent_id, session_id)
  2. if record is None: return await super().delete_session(...)
  3. messages = 分页读取该会话全部消息（list_messages + before 游标）
  4. 在一个平台事务内：
       upsert platform_trace_sessions（含统计与 retention_until）
       upsert platform_trace_messages（逐条）
  5. 归档事务提交成功后才调用 super().delete_session(...)
  6. 归档失败：记录错误日志，抛出异常，不删除
```

删除操作者信息由调用方提供：

- 用户删除自己的会话：`deleted_by = user_id`，用户名从当前认证用户取。
- 管理员删除：同上，记录管理员 id 与用户名。
- 无法取得上下文时（如系统清理），`deleted_by` 为空，用户名记 `system`。

实现上通过 `contextvars` 或显式参数传递“当前操作者”，避免污染 storage 的公开签名。推荐在 `ArchivingStorage` 上提供 `set_delete_actor(user_id, username)` 上下文管理器，由 FastAPI 中间件或删除路由在调用前设置。

### 7.3 `delete_message` 不做归档

Phase 1 **不在 storage 层归档单条消息**。AgentScope 的实时会话在已完成 Live 段落离开有界运行时窗口时会调用 `storage.delete_message`（`_webrtc_session._persist_state`），这不是用户删除；在 storage hook 中归档会在在线会话上写入归档行、产生保留期清不掉的孤儿消息，且归档错误会中断实时持久化循环。

平台 Phase 1 也没有用户可见的单条消息删除路由。因此不覆盖 `delete_message`；若未来版本新增该路由，应只在该路由内归档，永远不要放回 storage hook。

### 7.4 统计口径

对每条消息：

- `tool_call` 块数 → `tool_call_count`
- `tool_result` 块中 `state in {error, denied, interrupted}` → `tool_error_count`
- `usage.input_tokens` / `usage.output_tokens` → token 合计
- `message_count` = 消息条数（含 user/assistant/system）

会话级统计在归档事务内一次算完，写入归档会话行，列表页不再扫描 JSON。

### 7.5 归档失败策略

**fail closed**：归档失败时不删除数据，向调用方返回失败并记录包含 `session_id`、`user_id` 的错误日志。理由：审计完整性优先于“删除一定成功”；用户可重试删除。

### 7.6 并发与边界

- 归档不等待聊天运行锁，快照以读取时刻的消息为准；若删除时仍有回复在写入，最后几条消息可能不在快照中（见第 17 节）。
- 归档使用 upsert，重复删除/重试不会产生重复行。

## 8. 保留期与清理

新增配置：

```dotenv
CONVERSATION_ARCHIVE_RETENTION_DAYS=90   # 0 = 永久保留
CONVERSATION_ARCHIVE_PURGE_INTERVAL_SECONDS=86400
CONVERSATION_ARCHIVE_PURGE_BATCH_SIZE=500
```

行为：

- 只有已归档数据受保留期约束。在线会话不做自动清理。
- 后台任务按固定间隔启动，删除 `retention_until IS NOT NULL AND retention_until < now()` 的归档会话及其消息；按批删除，避免长事务。
- 使用 lifespan 内 `asyncio.create_task` 启动，与 `SandboxReaper` 相同的生命周期管理方式；失败只记日志，下个周期重试。
- 保留期配置变更只影响新归档记录；已有记录以归档时写入的 `retention_until` 为准。

## 9. 平台操作采集增强

### 9.1 审计动作

| 动作 | 来源 | 关联方式 |
| --- | --- | --- |
| `login` / `login_failed` | 现有 | 用户级 |
| `chat.submit` | `POST /chat/` | 缓冲请求体，记录 `session_id`、`agent_id` |
| `session.create` | `POST /sessions`、`POST /api/agents/{agent_id}/sessions` | 原生路由从请求体记录 `agent_id`（响应 id 由服务端生成，中间件无法获取，故不记 `session_id`）；平台路由显式记录 `session_id`、`agent_id` |
| `session.delete` | `DELETE /sessions/{session_id}` | 从路径提取 `session_id` |
| `space.create` / `space.rename` / `space.delete` | `spaces.py` 显式埋点 | `agent_id` + `space_id` |
| `file.write` | `PUT /workspace/files/text`（当前安装版本未提供该路由） | 从 query 记录 `path`、`agent_id`、`session_id`（可用时） |
| `skill.upload` / `skill.delete` | `POST /workspace/skill/upload`、`POST /workspace/skill/from-library`、`DELETE /workspace/skill/{name}` | 记录 `agent_id`、`session_id`（可用时）；删除从路径提取名称 |
| `mcp.add` / `mcp.remove` | `POST /workspace/mcp`、`POST /workspace/mcp/from-library`、`DELETE /workspace/mcp/{name}` | 记录 `agent_id`、`session_id`（可用时）；删除从路径提取名称 |
| `agent.*` / `credential.*` / `model.*` / `user.*` | 现有 | 管理端操作，用户级 |
| `trace.view` | 管理端追踪接口 | `session_id`、目标 `user_id` |

- AgentScope 2.0.12 没有通用文件上传/删除路由，因此工作区文件写入按 `file.write` 审计（当前安装版本未提供 `PUT /workspace/files/text`，该审计暂时休眠，待该路由存在后生效），工作区技能与 MCP 变更分别按 `skill.*` / `mcp.*` 审计。
- `file.write`、`skill.*`、`mcp.*` 只覆盖写操作，不记录读取，避免大量噪声。
- `chat.submit` 的 body 解析复用 `AuditMiddleware._buffer_json_body`，解析失败不影响请求继续。
- 原生 `/sessions/` 路由的响应 id 由服务端生成，中间件无法直接获取，只记录 `agent_id`；平台路由 `/api/agents/{id}/sessions` 在 `user_agents.py` 显式记录 `session_id`。

### 9.2 关联规则

- 精确关联：`audit_logs.session_id == session_id`。
- 时间窗口关联：`session_id IS NULL AND user_id == 目标用户 AND created_at BETWEEN session.created_at AND session.updated_at + 5 分钟`（live 与 archived 会话一致）。
- 返回结果中每条事件标记 `correlation: "session" | "time_window"`，UI 分别展示。

## 10. 后端 API

路由前缀 `/api/admin/traces`，全部依赖 `require_admin`。`require_admin` 已存在于 `security/auth.py`，与 `admin_stats` 一致。

### 10.1 会话列表

```
GET /api/admin/traces/sessions
  ?user_id=<required>
  &agent_id=<optional>
  &scope=live|archived|all      # 默认 all
  &from=<ISO8601>&to=<ISO8601>
  &page=1&page_size=20          # page_size <= 50
```

响应：

```json
{
  "items": [
    {
      "session_id": "...",
      "source": "live",
      "user_id": "...",
      "agent_id": "agent_abc123",
      "agent_name": "示例智能体",
      "workspace_id": "...",
      "name": "2026-12-08 10:00:00",
      "created_at": "...",
      "updated_at": "...",
      "deleted_at": null,
      "deleted_by_username": null,
      "message_count": null,
      "tool_call_count": null,
      "tool_error_count": null,
      "status": "active|archived"
    }
  ],
  "total": 0,
  "page": 1,
  "page_size": 20
}
```

实现说明：

- `user_id` 必填。管理端先选用户，再选该用户被分配的智能体（复用 `GET /api/admin/users/{user_id}/agents`）。
- 在线会话：通过 `platform_agent_assignments` 找到该用户被分配的 `(owner_id, agent_id)`，逐个调用 `storage.list_sessions(user_id, agent_id)`，再按时间合并、过滤、分页。用户被分配的智能体数量通常很少。
- 归档会话：查 `platform_trace_sessions`。
- 在线会话按 `updated_at` 过滤时间范围，归档会话按 `deleted_at` 过滤；`scope=all` 时若同一 `session_id` 同时存在在线与归档行（归档已提交但底层删除失败），只展示在线行。
- 在线会话的统计字段为 `null`，由 summary 接口按需计算；归档会话直接返回归档时统计。
- `agent_name` 通过分配信息 + 管理端已有智能体列表解析；解析不到时显示 `agent_id`。

### 10.2 完整消息

```
GET /api/admin/traces/sessions/{session_id}/messages
  ?user_id=<required>
  &before=<msg_id>      # 游标，取更早的消息
  &limit=20             # <= 50
```

响应：

```json
{
  "source": "live",
  "session": { "...": "会话元信息，同列表项" },
  "messages": [ { "id": "...", "role": "user", "name": "...", "content": [ ... ], "usage": { ... }, "created_at": "...", "finished_at": "...", "error": null } ],
  "has_more": true,
  "next_before": "msg_...|null"
}
```

- 在线：`storage.get_session(user_id, agent_id, session_id)` 校验归属后调用 `storage.list_messages(user_id, session_id, limit, before)`，返回 `Msg.model_dump(mode="json")`。
- 归档：校验 `platform_trace_sessions.user_id` 后查 `platform_trace_messages`，按 `created_at`/`msg_id` 倒序取一页，返回原 JSON。
- 每次成功返回写 `trace.view` 审计（管理员 id、目标用户、agent、session、source、页码/游标）。
- 消息内容不截断。长输出由 UI 折叠；分页防止一次返回过多消息。

### 10.3 会话概览

```
GET /api/admin/traces/sessions/{session_id}/summary?user_id=<required>
```

响应：

```json
{
  "source": "live",
  "message_count": 24,
  "tool_call_count": 9,
  "tool_error_count": 1,
  "prompt_tokens": 12000,
  "completion_tokens": 3400,
  "total_tokens": 15400,
  "started_at": "...",
  "last_message_at": "...",
  "duration_seconds": 1830,
  "tools": [
    {"name": "Bash", "calls": 3, "errors": 0, "total_duration_ms": 812, "max_duration_ms": 500}
  ]
}
```

- 在线：分页扫描消息计算；为避免大会话拖慢，summary 结果在进程内做短 TTL 缓存（例如 60 秒），键为 `(session_id, last_message_id)`。
- 归档：总数直接使用归档会话行；`tools` 明细在 summary 时扫描归档消息计算。归档会话行只存会话级汇总，不存工具明细。

### 10.4 平台操作时间线

```
GET /api/admin/traces/sessions/{session_id}/operations?user_id=<required>
```

响应：

```json
{
  "items": [
    {
      "id": "...",
      "action": "file.write",
      "resource_type": "workspace_file",
      "resource_id": "/path/a.txt",
      "detail": {"path": "/path/a.txt", "agent_id": "..."},
      "session_id": "...",
      "correlation": "session",
      "created_at": "..."
    }
  ],
  "total": 12,
  "truncated": false
}
```

按 9.2 的规则查询，按时间升序返回。v1 不分页，最多返回 500 条；超出时 `total` 给出真实总数，`items` 截断并在响应中返回 `truncated: true`。

- 时间窗口关联会包含该用户在会话存续期间的非会话操作（例如登录），这是预期内的噪声；带有不同非空 `session_id` 的行不会出现在本会话时间线中。

### 10.5 Langfuse 配置

```
GET /api/admin/traces/langfuse-link?session_id=<required>
```

响应：

```json
{
  "enabled": true,
  "url": "http://localhost:3000/project/demo/traces?sessionId=abc123"
}
```

- `enabled=false` 时 `url=null`。
- URL 由 `LANGFUSE_TRACE_URL_TEMPLATE` 渲染；模板必须包含 `{session_id}`，可选 `{base}`、`{project_id}`。
- 未配置模板时使用默认：`{base}/project/{project_id}/traces?sessionId={session_id}`；缺少 `project_id` 时只返回 `{base}` 并标记 `url` 可能不精确。

## 11. 管理端 UI

新增页面 `admin-web/src/pages/TracesPage.tsx`，导航项「对话追踪」（`HistoryOutlined`，路由 `/traces`）。页面为三段式：

1. **筛选区**
   - 用户：搜索选择，数据来自 `GET /api/admin/users?query=`。
   - 智能体：选择用户后加载 `GET /api/admin/users/{id}/agents`。
   - 时间范围：`DatePicker.RangePicker`。
   - 数据范围：在线 / 已归档 / 全部。
   - 「刷新」按钮。

2. **会话列表**（左侧或上方）
   - 列：会话名、智能体、创建时间、最后活动、来源标签（在线/已归档）、删除人。
   - 分页。
   - 点击选中后加载详情。

3. **详情区**（右侧或下方），Tabs：
   - **概览**：`Descriptions` 展示归属、智能体、模型、时间、统计；工具耗时排行用表格。
   - **对话时间线**：按时间渲染：
     - 用户消息：文本气泡。
     - AI 文本：文本气泡。
     - thinking：默认折叠的灰色块。
     - 工具调用卡片：工具名、状态标签（成功/失败/拒绝/中断/运行中）、耗时、参数（JSON 格式化）、结果输出（默认折叠，失败标红）。按 `tool_call.id` 与结果配对。
     - `data` 附件：显示类型/大小占位。
     - 无工具调用的普通消息不特殊处理。
   - **平台操作**：时间线；精确关联用实心标记，时间窗口关联用虚线/浅色标记并加说明。
   - **Langfuse**：`enabled=true` 时显示「在 Langfuse 查看链路」按钮，新窗口打开。

UI 只依赖 Ant Design，不直接复用 `user-web` 的聊天组件（两个前端独立），工具渲染器在 `admin-web/src/components/trace/` 下做简化实现。

`api/client.ts` 的鉴权、错误处理沿用现有模式。

## 12. Langfuse 集成

### 12.1 配置项

在 `Settings` 中新增（环境变量同名大写）：

```dotenv
LANGFUSE_ENABLED=false
LANGFUSE_HOST=http://langfuse-web:3000
LANGFUSE_PUBLIC_URL=http://localhost:3000
LANGFUSE_PUBLIC_KEY=
LANGFUSE_SECRET_KEY=
LANGFUSE_PROJECT_ID=
LANGFUSE_TRACE_URL_TEMPLATE=
LANGFUSE_ENVIRONMENT=production
```

### 12.2 后端启动逻辑

新增 `backend/src/agent_platform/trace/langfuse.py`：

- `setup_langfuse(settings) -> LangfuseRuntime | None`
  - 未启用或缺 public/secret key：记录 warning 并返回 `None`，不创建 `TracerProvider`，应用启动继续。
  - 启用：创建 `TracerProvider(resource=Resource({SERVICE_NAME: "agent-platform", "deployment.environment": ...}))`，挂 `BatchSpanProcessor`，导出到 `{LANGFUSE_HOST}/api/public/otel/v1/traces`，使用 Basic Auth（`base64(public_key:secret_key)`）。
  - 设置 `trace.set_tracer_provider(provider)`。
  - 返回 `LangfuseRuntime`（持有 provider），其 `shutdown()` 在 AgentScope lifespan 退出后（含启动失败与异常退出的 finally 路径）恰好调用一次，用于 flush 剩余 spans。
- `extra_agent_middlewares` 工厂中，启用时按以下顺序追加（即实际执行顺序）：
  1. 既有的沙箱保活中间件 `SandboxKeepaliveMiddleware`（工作区支持时挂载，保持原位置）。
  2. `PlatformTracingMiddleware(user_id, agent_id, session_id)`：开启名为 `agent.reply` 的父 span，设置属性 `langfuse.user.id`、`langfuse.session.id`、`langfuse.trace.name`（`session:<session_id>`）、`langfuse.trace.metadata.agent_id`，再委托后续中间件。
  3. `TracingMiddleware()`：AgentScope 自带，产生 reply / model call / tool 执行 spans。
- 父 span 先于子 span：`PlatformTracingMiddleware` 位于 `TracingMiddleware` 之前，保证子 span 挂在父 span 下。
- `PlatformTracingMiddleware` 只放 id 维度（用户、会话、智能体），不发送消息正文、thinking、工具输入输出等任何内容；链路内容完全由 AgentScope 的内置 spans 产生。
- 未启用时上述 Langfuse 中间件都不挂载，不创建 provider/exporter，不发起任何网络请求；工厂行为与 Phase 1/2 完全一致。

属性名取自 Langfuse 当前的 OpenTelemetry 文档；AgentScope 已设置 `gen_ai.conversation.id`（会话 id），`PlatformTracingMiddleware` 仅补充用户、会话、智能体维度。

### 12.3 Docker Compose

- Langfuse 相关服务放入独立 profile：

```yaml
services:
  langfuse-db-init:
    profiles: ["langfuse"]
    ...
  langfuse-web:
    profiles: ["langfuse"]
    ...
  langfuse-worker:
    profiles: ["langfuse"]
    ...
  langfuse-clickhouse:
    profiles: ["langfuse"]
    ...
  langfuse-minio:
    profiles: ["langfuse"]
    ...
```

- profile 内共 5 个服务：`langfuse-web`、`langfuse-worker`、`langfuse-clickhouse`、`langfuse-minio`，以及一次性 `langfuse-db-init`（幂等创建数据库后退出）。
- 启动方式：

```bash
LANGFUSE_ENABLED=true docker compose --profile langfuse up -d
```

- 不启用 profile 时，现有 `docker compose up -d` 行为不变。
- Postgres：复用平台 Postgres，使用独立数据库 `langfuse`（`LANGFUSE_DB_NAME` 可覆盖）；由一次性服务 `langfuse-db-init` 幂等执行 `CREATE DATABASE ... TEMPLATE template0`。
- Redis：复用平台 Redis，使用 db 1（`REDIS_CONNECTION_STRING=redis://redis:6379/1`）。
- MinIO：新增容器与 volume，仅 profile 内使用；宿主端口 `9100`（S3 API）与 `9101`（console）。
- ClickHouse、MinIO 数据使用命名卷持久化；`langfuse-web` 对外暴露 `LANGFUSE_WEB_PORT`（默认 `3000`）。
- 生产环境必须替换默认的 `LANGFUSE_SALT`、`LANGFUSE_ENCRYPTION_KEY`、`LANGFUSE_NEXTAUTH_SECRET`（分别注入容器内的 `SALT`、`ENCRYPTION_KEY`、`NEXTAUTH_SECRET`），并同步设置 `LANGFUSE_NEXTAUTH_URL`。
- `.env.example` 增加上述配置及说明；`docker-compose.yml` 中后端服务传入 Langfuse 相关环境变量。
- 若复用平台 Postgres/Redis 在 Langfuse 版本升级时过于脆弱，允许在 profile 内改用 Langfuse 专用 Postgres/Redis；该选择不改变平台其他部分。
- 已验证：`docker compose config -q` 与 `docker compose --profile langfuse config -q` 均通过（仅配置校验）；Langfuse 栈的运行时端到端联调尚未执行。

### 12.4 降级

- Langfuse 不可达：`BatchSpanProcessor` 记录并丢弃 spans，聊天不受影响。
- 关闭开关：不注册 provider、不挂中间件、不导出。

## 13. 代码结构

```
backend/src/agent_platform/
  db/models.py                     # 新增归档模型、AuditLog.session_id
  trace/__init__.py
  trace/storage.py                 # ArchiveStore, ArchivingStorage, delete actor context
  trace/stats.py                   # 从 Msg payload 提取统计
  trace/retention.py               # 保留期清理任务
  trace/api.py                     # /api/admin/traces 路由
  trace/langfuse.py                # OTel provider 与 PlatformTracingMiddleware
  app/config.py                    # 新配置
  app/runtime.py                   # 装配 storage、路由、清理任务、Langfuse
  api/middleware.py                # 审计增强（chat/session/file）
  api/spaces.py                    # 空间操作审计
backend/alembic/versions/
  b2c3d4e5f6a7_conversation_trace.py
backend/tests/
  test_trace_archive.py
  test_trace_api.py
  test_trace_retention.py
  test_trace_langfuse.py
admin-web/src/
  pages/TracesPage.tsx
  components/trace/...             # 会话列表、时间线、工具卡片
  layouts/AdminLayout.tsx          # 导航
  App.tsx                          # 路由
```

## 14. 安全、隐私与错误处理

### 安全

- 所有追踪接口依赖 `require_admin`；非管理员 403。
- 访问在线消息前校验 `storage.get_session(user_id, agent_id, session_id)`；访问归档前校验归档行的 `user_id` 与 `session_id`，防止越权读取。
- 管理端查看完整内容写 `trace.view` 审计，包含管理员、目标用户、会话、来源。
- 管理端不提供删除归档记录的接口；归档只能由保留期任务清理。

### 隐私

- 完整展示 thinking、工具输入输出和文件内容（已确认）。长内容默认折叠，避免误暴露在屏幕上。
- 归档表与在线消息同样包含敏感内容，访问控制与审计规则一致。

### 错误处理

| 场景 | 行为 |
| --- | --- |
| 归档失败 | 中止删除，返回失败，记录日志 |
| 在线会话不存在/不属于该用户 | 404 |
| 归档记录不存在/不属于该用户 | 404 |
| Langfuse 导出失败 | 丢弃 span，聊天不受影响 |
| Langfuse 配置不完整但已启用 | 启动日志警告，按未启用处理 |
| 保留期清理失败 | 记录日志，下个周期重试 |
| 消息 JSON 结构异常 | 跳过统计字段并保留原始 payload，日志告警 |

## 15. 测试策略

### 后端单元/集成测试

- `test_trace_archive.py`
  - 删除会话后归档会话行与全部消息，统计正确（工具调用、失败、token）。
  - 会话归档重试幂等（归档已提交、底层删除失败后重试不丢消息）。
  - 归档写入失败时 `delete_session` 抛错且原数据仍在。
  - 归档 actor 记录正确。
- `test_trace_storage.py`
  - `delete_message` 删除在线消息但不写归档行（实时压缩不应产生归档）。
- `test_trace_retention.py`
  - 保留期 0 不清理。
  - 过期归档被删除，未过期保留。
  - 分批删除与消息联动。
- `test_trace_api.py`
  - 在线会话列表、归档会话列表、`scope=all` 合并。
  - 消息游标分页与 `has_more`。
  - 非管理员 403。
  - 越权 `user_id`/`session_id` 404。
  - `trace.view` 审计写入。
  - summary 统计正确。
  - operations 精确/时间窗口关联标记。
- `test_trace_langfuse.py`
  - `LANGFUSE_ENABLED=false`：不创建 provider、中间件工厂不包含 tracing。
  - `LANGFUSE_ENABLED=true` 且 key 完整：provider 与中间件存在。
  - 配置不完整：降级为未启用。

### 审计测试

- `chat.submit` 记录 `session_id`。
- `session.delete`、`space.*`、`file.write` / `skill.*` / `mcp.*` 动作与关联正确。

### 前端验收

- 使用 webapp-testing：登录管理员 → 选择用户/智能体 → 打开会话 → 查看工具卡片、失败标记、thinking 折叠、平台操作、Langfuse 按钮（开关关闭时隐藏）。

## 16. 交付分期

| 阶段 | 内容 | 验收 |
| --- | --- | --- |
| Phase 1 | 归档模型/迁移、`ArchivingStorage`、保留期任务、会话/消息/summary API、管理端追踪页（对话时间线） | 在线与已删除会话都能在管理端完整查看 |
| Phase 2 | 审计增强（`session_id` 列、chat/session/space/file 事件）、平台操作时间线 | 会话详情能看到平台操作并与对话对照 |
| Phase 3 | Langfuse compose profile、OTel 导出、`PlatformTracingMiddleware`、链路跳转 | 开启开关后 Langfuse 可见 trace；关闭后无任何变化 |

Phase 1 不依赖 Phase 2/3，可独立交付。每个阶段对应独立的实现计划与测试。

## 17. 已知限制

- **团队/子智能体会话**：平台目前不创建 AgentScope 团队（`backend/src/agent_platform` 中无 `team` 用法），因此 Phase 1 不存在 worker 会话，删除时只归档被删除的会话本身。若将来采用团队，AgentScope 的级联删除会绕过公开删除 hook，必须把归档扩展到 worker 会话，并按 `team_id` 聚合。
- **时区**：AgentScope 消息块时间戳是服务端本地时间，平台时间戳按 naive UTC 存储。后端应在 UTC 时区运行；compose 默认 `TZ=UTC`。同一会话内的排序与耗时不受影响，但非 UTC 主机上展示的墙上时间会错标。
- **在线会话统计**：`message_count` 等字段在列表页为空，需要打开 summary 才计算，避免列表扫描大量 JSON。
- **删除时的并发回复**：快照以读取时刻为准，不等待聊天运行锁；若删除时仍有回复进行中，最后几条消息可能不在快照中。
- **全文检索**：本期不做，只有用户/智能体/时间/会话 id 过滤。
- **Langfuse 跳转**：默认模板依赖 Langfuse UI 的 URL 结构；不同版本可通过 `LANGFUSE_TRACE_URL_TEMPLATE` 覆盖。可用的跳转链接还要求配置 `LANGFUSE_PUBLIC_URL` 与 `LANGFUSE_PROJECT_ID`。
- **Langfuse 链路范围**：链路只覆盖开启开关后新产生的调用；历史会话与历史消息不会补导到 Langfuse，对无 trace 的旧会话点击跳转可能打开空结果。
- **Langfuse 版本升级**：自托管栈依赖 Langfuse 镜像的 compose 变量（ClickHouse、MinIO/S3、Redis、NextAuth 等），升级 Langfuse SDK 或镜像版本时可能需要同步调整 `docker-compose.yml` 与 `.env`；升级前应重新执行 `docker compose config -q` 校验。
- **附件**：只显示占位，不提供下载。

## 18. 验收清单

- [ ] 管理员能在「对话追踪」选择用户与智能体，看到在线与归档会话。
- [ ] 打开会话能看到完整消息与工具调用卡片，失败可见、耗时可见。
- [ ] 用户删除会话后，管理员在保留期内仍能查看。
- [ ] 保留期到期后归档自动清理，在线会话不受影响。
- [ ] 平台操作出现在会话时间线，精确/时间窗口关联有区分。
- [ ] 管理员查看对话留下 `trace.view` 审计。
- [ ] `LANGFUSE_ENABLED=false` 时现有部署与行为不变。
- [ ] `LANGFUSE_ENABLED=true` 时 Langfuse 能看到按 session 关联的 trace，详情页跳转可用。
