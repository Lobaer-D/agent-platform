# 智能体空间（Agent Spaces）设计

- 日期：2026-12-04
- 状态：已确认
- 分支：`feat/agent-spaces`

## 1. 背景与问题

当前平台使用 `LocalWorkspaceManager`，工作目录固定为 `basedir/<agent_id>`
（`agentscope-main/src/agentscope/app/workspace_manager/_local_workspace_manager.py:131`），
完全忽略 `user_id` 与 `workspace_id`。后果是：

- 同一智能体下所有用户共用一个目录；
- 用户 A 上传的文件，用户 B 在同一个智能体里也能看到；
- 多个会话之间没有明确的文件共享边界，容易串台。

AgentScope 本身已经具备三种隔离粒度（`PER_USER` / `PER_AGENT` / `PER_SESSION`），
并且会话配置中的 `workspace_id` 是不可变字段，多个会话可以显式绑定同一个
`workspace_id`（`agentscope-main/src/agentscope/app/_router/_schema/_session.py`）。
因此本次改动不需要改 AgentScope 的模型，只需在平台层引入“空间”，
并让本地工作区按 `workspace_id` 落盘。

## 2. 目标与非目标

### 目标

1. 用户之间彻底隔离：同一智能体下，用户 A 的空间目录与用户 B 的互不可见。
2. 引入一等公民“空间”：
   - 空间归属于 `(user_id, agent_id)`；
   - 一个空间下可以有多个会话；
   - 同一空间内的会话共享上传文件与产物；
   - 不同空间互相隔离。
3. 新建会话默认落在当前选中的空间；没有选中空间时自动创建一个临时空间。
4. 对话界面用两级列表呈现“空间 → 会话”。

### 非目标（本次不做）

- 空间在用户之间共享或协作；
- 跨智能体共享空间；
- 把已有会话迁移到另一个空间（`workspace_id` 不可变）；
- 旧数据迁移与自动归属推断；
- 空间配额、文件回收站、空间级权限。

## 3. 方案总览

```
用户 A ── 智能体 X ── 空间 S1 (workspace_id = S1) ── 会话 1、会话 2
                  └─ 空间 S2 (workspace_id = S2) ── 会话 3
用户 B ── 智能体 X ── 空间 S3 (workspace_id = S3) ── 会话 4

磁盘：
data/workspaces/<S1>/   # 会话 1、2 共享
data/workspaces/<S2>/   # 会话 3
data/workspaces/<S3>/   # 用户 B，互不可见
```

核心约定：

- **空间 ID 就是 `workspace_id`**，不再额外引入映射表。
- 工作区目录按 `workspace_id` 划分，而不是 `agent_id`；由平台侧的
  `LocalWorkspaceManager` 子类实现（见 5.1）。
- 平台创建的会话显式传入 `workspace_id = space.id`；其它路径创建的会话
  （如定时任务）由 `PER_SESSION` 兜底，每个会话独立目录，避免再次串台。

## 4. 数据模型

新增表 `platform_spaces`（定义在 `backend/src/agent_platform/models.py`）：

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | `String(32)` PK | UUID hex，同时作为 `workspace_id` |
| `user_id` | `String(255)` | 归属用户，索引 |
| `agent_id` | `String(255)` | 归属智能体，索引 |
| `name` | `String(128)` | 展示名 |
| `auto_created` | `Boolean` 默认 `false` | 自动创建的临时空间为 `true` |
| `created_at` | `DateTime` | |
| `updated_at` | `DateTime` | |

建议索引：`(user_id, agent_id)`。

会话与空间的关联不建新表：

```
SessionConfig.workspace_id == PlatformSpace.id
```

前端从会话列表 `GET /sessions/` 返回的 `session.config.workspace_id` 分组即可。

## 5. 后端设计

### 5.1 工作区目录

**重要前提**：后端运行时依赖的是 PyPI 安装的 `agentscope 2.0.12`
（`backend/.venv/Lib/site-packages/agentscope`，容器内同理来自 `uv.lock`），
仓库里的 `agentscope-main/` 只是参考源码，**修改它不会影响运行时**。
因此不在 `agentscope-main` 里改，而是在平台侧新增子类。

新增 `backend/src/agent_platform/workspace_manager.py`：

```python
class SpacedLocalWorkspaceManager(LocalWorkspaceManager):
    """LocalWorkspaceManager whose workdir is keyed by workspace_id."""

    async def get_workspace(...):
        # 复制上游 2.0.12 的缓存/重建逻辑，唯一差异：
        workdir = os.path.join(self._basedir, workspace_id)
```

- `get_workspace` 整体覆写（上游没有提供路径钩子），复制其缓存与
  `initialize()` 流程，只把 workdir 改成基于 `workspace_id`；
- 已废弃的 `create_workspace` 同样覆写，保持行为一致；
- 在注释中标注“mirrors agentscope 2.0.12”，升级依赖时需要复核。

约束：

- `workspace_id` 必须能安全用作目录名。平台只接受 `[0-9a-f]{32}` 的空间 ID；
  `assign_workspace_id` 生成的摘要/随机 ID 也满足该约束。实现时对非法值
  直接拒绝，禁止 `/`、`\`、`.` 开头等。
- `workdir` 仍由 `workspace_id` 确定性推导，缓存键也已经是 `workspace_id`，
  不需要新增查询。

平台运行时（`backend/src/agent_platform/runtime.py`）构造管理器时：

```python
SpacedLocalWorkspaceManager(
    basedir=settings.workspace_dir,
    isolation=IsolationPolicy.PER_SESSION,
)
```

理由：平台的会话都会显式绑定空间；`PER_SESSION` 只影响绕过平台创建的会话，
让它们至少不会落回共享目录。

### 5.2 空间生命周期

- **创建**：用户手动创建，或新建会话时由后端自动创建。
- **改名**：更新 `name`；若 `auto_created == true`，同时置为 `false`，
  视为用户已接管，不再自动清理。
- **删除**：仅当空间下没有会话且根目录没有用户文件时允许。
  - 有会话 → `409`；
  - 有用户文件 → `409`；
  - 删除时先 `workspace_manager.close(space_id)`，再删除目录。
- **自动清理**：`auto_created == true` 且无会话、无用户文件的空间，
  在 `GET /spaces` 与创建会话时惰性清理；清理时同样先关闭管理器中的
  工作区实例，再删除对应目录。

“用户文件”判定：工作区根目录下，排除以下内部条目后仍有任何条目：

```
skills/  sessions/  data/  .mcp  .skill-staging-*
```

目录不存在视为空。

### 5.3 API

所有接口挂在平台路由下，沿用现有鉴权与 `AgentAssignment` 校验。

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/agents/{agent_id}/spaces` | 空间列表，附 `session_count`、`last_active_at`；惰性清理 |
| `POST` | `/api/agents/{agent_id}/spaces` | 手动创建空间 `{name?}`，默认名“新空间” |
| `PATCH` | `/api/agents/{agent_id}/spaces/{space_id}` | 改名 `{name}` |
| `DELETE` | `/api/agents/{agent_id}/spaces/{space_id}` | 删除（空空间） |
| `POST` | `/api/agents/{agent_id}/sessions` | 增加可选 `{space_id}`，返回增加 `space_id` |

`GET /spaces` 响应示例：

```json
{
  "items": [
    {
      "id": "9f2c...",
      "name": "生态环境项目",
      "auto_created": false,
      "session_count": 3,
      "last_active_at": "2026-12-04T07:49:29Z"
    }
  ]
}
```

`session_count` 与 `last_active_at` 来自该 `(user, agent)` 下的会话列表按
`workspace_id` 聚合，不额外建索引；`last_active_at` 取该空间内会话
`updated_at` 的最大值，没有会话时为空间自身的 `updated_at`。

### 5.4 会话创建流程

修改 `backend/src/agent_platform/routers/user_agents.py::create_agent_session`：

1. 校验智能体已分配给当前用户（现有逻辑）。
2. 解析空间：
   - 请求带 `space_id`：查询 `platform_spaces`，校验
     `user_id == 当前用户` 且 `agent_id == 请求的智能体`，否则 `404`；
   - 未带 `space_id`：创建 `PlatformSpace(auto_created=True, name="临时空间 ...")`。
3. `SessionConfig(workspace_id=space.id, ...)`，不再调用
   `manager.assign_workspace_id`。
4. 其余预设、凭据、`_apply_workspace` 逻辑保持不变。
5. 响应返回 `{session_id, space_id, warnings}`。

临时空间命名：`临时空间 MM-DD HH:mm`，使用服务器本地时间。容器默认 UTC 时，
如需本地时区展示，应在部署层设置 `TZ`；本次不为此改代码。

### 5.5 权限与安全

- **不接受客户端传任意 `workspace_id`**：只接受 `space_id`，并由后端查表
  校验归属后转换为 `workspace_id`，防止越权访问他人目录。
- 所有空间接口先执行与创建会话相同的 `AgentAssignment` 校验。
- 删除空间前二次确认由前端负责；后端只做状态校验。

## 6. 前端设计

### 6.1 API 层

`user-web/src/api/platform.ts` 增加：

```ts
listSpaces(agentId)
createSpace(agentId, name?)
renameSpace(agentId, spaceId, name)
deleteSpace(agentId, spaceId)
createPlatformSession(agentId, spaceId?)
```

`createPlatformSession` 改为可传 `space_id`，返回值类型增加 `space_id`。

### 6.2 侧边栏

`user-web/src/pages/chat/index.tsx` 的侧边栏改为两级：

```
智能体选择器
[新建空间] [新建会话]
▾ 空间 A（3）            ⋯ 改名 / 删除
    会话 1
    会话 2
    会话 3
▸ 空间 B（1）
▸ 历史会话（旧工作区）   # 只读分组
```

- 会话按 `session.config.workspace_id === space.id` 归组。
- `workspace_id` 不在任何空间中的会话放入“历史会话”，只能打开/删除，
  不能在其中新建会话。
- 当前选中空间记在 `localStorage`，键为 `(user_id, agent_id)`。
- “新建会话”：
  - 有选中空间 → 传 `space_id`；
  - 无选中空间 → 不传，后端自动建临时空间；创建成功后刷新列表并选中新空间。
- 空间行的删除按钮：后端 `409` 时用 toast 展示原因（有会话 / 有文件）。
- 改名：复用现有对话框模式，成功后若 `auto_created` 被置为 false，
  刷新列表即可。

### 6.3 会话页

路由 `/chat/:agentId/:sessionId` 不变。打开会话时根据
`session.config.workspace_id` 反查所属空间并在侧边栏高亮。

## 7. 迁移与兼容

- 新增 Alembic 迁移创建 `platform_spaces` 表。
- **不迁移旧数据**：旧目录 `data/workspaces/<agent_id>` 原样保留但不再挂载；
  旧会话仍指向它们原来的 `workspace_id`，在新区划下目录不存在，打开后工作区为空。
- 旧会话在工作区路径变更后无法恢复原文件。这是本次明确接受的取舍。
- 旧会话统一显示在“历史会话”分组；后续如需处理，可另起迁移任务。

## 8. 测试计划

### 后端单测（临时目录）

1. 两个用户、同一智能体 → 工作目录不同，互相读不到文件。
2. 同一用户、两个空间 → 工作目录不同。
3. 同一空间、两个会话 → 同一目录，后建会话能读到前一会话上传的文件。
4. 不传 `space_id` 创建会话 → 自动生成 `auto_created=true` 的空间。
5. 删除有会话的空间 → `409`。
6. 删除根目录有用户文件的空间 → `409`。
7. 删除空的手动空间 → 成功，目录被移除。
8. 删除自动空间的最后一个会话 → 下次 `GET /spaces` 自动清理该空间。
9. 越权：用户 A 使用用户 B 的 `space_id` 创建会话 → `404`。
10. 非法 `workspace_id`（含 `/`、`..`）不能作为目录名。

### 端到端

用户端创建空间 → 在空间内新建会话 → 上传文件 → 在同一空间新建第二个会话
→ 第二个会话能读取文件；在另一个空间新建会话 → 读取不到。

## 9. 风险与开放问题

- **旧数据不可见**：路径切换后旧会话工作区为空。已确认接受。
- **空间数量增长**：自动临时空间依赖惰性清理；若用户保留大量空的自建空间，
  列表会变长，但不会影响隔离。
- **技能重复安装**：每个空间各自维护 `skills/<agent_id>`；空间多时会重复占用
  磁盘。本次接受，后续可按内容寻址优化。
- **时区**：临时空间名称使用服务器本地时间；容器默认 UTC，必要时通过 `TZ` 调整。
- **删除智能体后的孤儿空间**：管理员删除智能体后，平台空间记录可能残留；
  列表接口在智能体不存在时返回 `404`，不做主动级联。后续可加维护任务。

## 10. 实施顺序（高层）

1. 新增 `SpacedLocalWorkspaceManager` 子类，接入平台运行时并设置
   `PER_SESSION` 兜底策略。
2. 新增 `PlatformSpace` 模型与 Alembic 迁移。
3. 实现空间 CRUD 与会话创建时的空间解析、权限校验。
4. 后端单测。
5. 前端 API 层与侧边栏两级列表。
6. 端到端验证与旧会话兼容展示。
