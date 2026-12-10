# 用户端：空间会话与临时会话分离 — 设计

## 背景

用户端聊天页目前把所有内容放在同一套侧栏里：空间列表、每个空间下的会话、临时会话分组，以及历史遗留会话分组混排。空间是「共享工作区」的容器，临时会话是「一次性对话」，两者语义不同，混在一起会让用户难以判断当前对话会不会保留文件、哪些会话属于同一个工作区。

本次把两者拆成两个入口：

- 图标栏的「聊天」→ 临时会话。
- 图标栏新增的「空间」→ 空间及其内部会话。

后端接口与数据模型不变。

## 目标

1. 图标栏新增「空间」入口，与「聊天」并列。
2. 聊天页只处理临时会话与历史遗留会话。
3. 空间页用两级左侧栏：空间列表 → 某空间的会话列表；右侧聊天区复用现有 `ChatViewport`。
4. 进入空间时自动打开该空间最近的会话。
5. 视觉上与现有聊天页保持一致：同样的侧栏外壳、圆角、间距、菜单与空状态。
6. 浏览器前进/后退、刷新、旧链接都能落到正确位置。

## 非目标

- 不做会话在空间之间移动。
- 不做多个空间并排或空间内多标签。
- 不改后端接口、数据库或空间/工作区语义。
- 不重做聊天区内部的模型、权限、工作区抽屉等功能。

## 信息架构

```
图标栏
├── 聊天  /chat        → 临时会话 + 历史会话
├── 空间  /spaces      → 空间列表 → 空间内会话
└── 退出
```

图标栏「空间」使用 `Boxes` 图标（`lucide-react`），tooltip 文案「空间」；`pathname` 以 `/spaces` 开头时高亮。

## 路由与状态

### 路由

新增：

```
/spaces/:agentId?/:spaceId?/:sessionId?
```

聊天路由保持：

```
/chat/:agentId?/:sessionId?/:memberId?
```

### 重定向规则

| 当前 URL | 行为 |
|---|---|
| `/spaces` | 取 `localStorage.spaces_last_agent`，不存在则第一个智能体；`replace` 到 `/spaces/:agentId` |
| `/spaces/:agentId` | 一级：空间列表；聊天区显示「选择一个空间」空状态 |
| `/spaces/:agentId/:spaceId` | 二级：若该空间有会话，`replace` 到最近会话（`updated_at` 倒序第一个）；否则聊天区显示空状态 + 「新建会话」 |
| `/spaces/:agentId/:spaceId/:sessionId` | 会话不属于该空间或已不存在时，`replace` 到 `/spaces/:agentId/:spaceId` |
| `/spaces/:agentId/:spaceId` 中 spaceId 不存在 | `replace` 到 `/spaces/:agentId` |
| `/chat/:agentId/:sessionId` 中 sessionId 属于某个空间 | `replace` 到 `/spaces/:agentId/:spaceId/:sessionId`，兼容旧链接 |
| `/chat/:agentId`（无 session） | 只在临时/历史会话里挑选，忽略空间会话 |

### URL 为唯一事实来源

与现有聊天页一致：空间页的所有选择都是 `navigate(...)`，组件不复制 URL 状态到 React state。这样刷新、分享链接、浏览器前进后退都自然可用。

智能体选择记忆在 `localStorage.spaces_last_agent`，与聊天页的 `chat_last_agent` 分开，避免两个入口互相覆盖。

## 空间页

### 一级：空间列表

左侧栏结构（自上而下）：

1. 标题行：「空间」+ 智能体下拉（`AgentSelect`，切换后 `navigate('/spaces/:newAgentId')`）。
2. 操作区：「新建空间」按钮。
3. 空间列表：
   - 每行显示空间名称、会话数徽标。
   - 点击行进入 `/spaces/:agentId/:spaceId`。
   - 行尾「更多」菜单：新建会话、重命名、删除。
4. 加载失败：栏内 `Alert` + 重试。
5. 无空间：`Empty` 空状态 + 「新建空间」。

右侧聊天区：空状态「从左侧选择一个空间开始」。

### 二级：空间内会话

左侧栏结构：

1. 返回行：`ChevronLeft` + 空间名，点击回 `/spaces/:agentId`。
2. 操作区：「新建会话」按钮（创建到当前空间）。
3. 会话列表：只显示 `workspace_id === spaceId` 的会话，复用 `SessionRow`，支持重命名/删除。
4. 空间操作：返回行右侧「更多」菜单（重命名空间、删除空间）。
5. 无会话：`Empty` 空状态 + 「新建会话」；聊天区同样提示新建。

右侧聊天区：`ChatViewport`，`agentId`/`sessionId` 来自 URL。

### 操作语义

- **新建空间**：`createSpace(agentId)` → 刷新空间列表 → `navigate('/spaces/:agentId/:newSpaceId')`。
- **新建会话**：`createPlatformSession(agentId, spaceId)` → 刷新会话与空间列表 → `navigate('/spaces/:agentId/:spaceId/:sessionId')`。
- **重命名空间**：复用 `SpaceNameDialog`。
- **删除空间**：复用 `DeleteDialog`；成功后若当前在该空间则回一级，并刷新列表。
- **重命名/删除会话**：与聊天页相同的 `RenameSessionDialog` / `DeleteDialog`；删除当前会话后回 `/spaces/:agentId/:spaceId`。

## 聊天页

保留现有外壳与 `ChatViewport`，做减法：

- 移除：空间分组、空间下拉、「新建空间」按钮、`selectedSpaceId` 及其 `localStorage`、空间重命名/删除弹窗。
- 保留：智能体选择、新会话按钮（始终创建临时会话）、临时会话分组、历史会话分组。
- 仍调用 `useSpaces(agentId)`，只用于把空间会话从列表里排除；不渲染空间。
- 会话列表分类：
  - `workspace_id` 属于 `spaces` → 空间会话，不显示。
  - `isTemporaryWorkspaceId(workspace_id)` → 临时会话。
  - 其余 → 历史会话分组。
- 无 session 时的自动选择只从临时/历史会话里挑；若一个都没有，显示空状态。
- `ChatTourController` 的 `sessionsCount` 使用过滤后的数量，`tour-create-session` id 保持不变。

## 共享代码

| 单元 | 职责 |
|---|---|
| `hooks/useSessionActions.ts` | 封装会话重命名/删除的弹窗状态与处理；入参 `agentId` 与删除后的回调；聊天页和空间页共用 |
| `components/session/SessionGroup.tsx` | 可折叠的会话分组（从 `SpaceList` 抽出），用于临时/历史分组 |
| `lib/session-groups.ts` | `groupSessions(spaces, sessions)`：返回 `{ bySpace, temporary, legacy }` |
| `components/space/SpaceSidebar.tsx` | 空间页一/二级左侧栏；一级列表与二级会话列表 |
| `pages/spaces/index.tsx` | 空间页外壳：路由解析、重定向、空间/会话创建与删除、渲染 `SpaceSidebar` + `ChatViewport` |
| `App.tsx` | 注册 `/spaces/...` 路由 |
| `AppSidebar.tsx` | 新增「空间」图标入口 |

现有 `components/space/SpaceList.tsx` 在拆分完成后不再被引用，删除；其中 `SessionGroup` 与 `groupSessions` 迁出。

## 视觉规范

- 空间页与聊天页使用同一套 `Sidebar` 外壳：`p-2 gap-2`、`rounded-[22px]`、相同宽度。
- 一级/二级共用同一列，不叠加第二列；切换时整列内容替换，避免四列拥挤。
- 选中态、hover、更多菜单、徽标样式与聊天页一致。
- 二级返回行使用 `ChevronLeft`，空间名 `truncate`。
- 空状态、加载态、错误态复用 `Empty`、`Skeleton`/`Spin`、`Alert`。
- 移动端：空间栏使用 `collapsible="offcanvas"`，与聊天页一致；从图标栏进入时自动关闭移动端抽屉。

## 数据流

```
URL params
  ├─ agentId → useAgents / useSessions(agentId) / useSpaces(agentId)
  ├─ spaceId → 当前空间（一级为 undefined）
  └─ sessionId → ChatViewport
```

- 会话与空间列表由 React Query 缓存；创建/删除后同时 `refetchSessions` 与 `refetchSpaces`，保证计数与自动清理一致。
- 「最近会话」按 `session.updated_at` 倒序取第一个，仅在该空间内。
- 删除空间/会话后清理 `client-external-tool-store` 中对应的选择（沿用聊天页现有做法）。

## 错误处理与边界

| 场景 | 行为 |
|---|---|
| 空间列表加载失败 | 栏内 `Alert` + 重试 |
| 会话列表加载失败 | 栏内 `Alert` + 重试 |
| 新建会话 409（未配置默认模型） | 沿用 `client` 的 toast |
| 删除空间 409（非空/有文件） | 沿用 `client` 的 toast，弹窗关闭 |
| URL 中 spaceId 已删除 | `replace` 到一级 |
| URL 中 sessionId 不属于该空间 | `replace` 到二级 |
| 旧链接指向空间会话 | 从 `/chat/...` `replace` 到 `/spaces/...` |
| 空间页无任何空间 | 一级空状态 + 新建空间 |

## 测试与验收

- `cd user-web && npm run build` 通过。
- 手动验收：
  1. 图标栏「聊天」只显示临时会话与历史会话；新建会话仍是临时会话。
  2. 图标栏「空间」进入空间列表；切换智能体后列表跟随。
  3. 点空间 → 会话列表 → 自动打开最近会话；无会话时显示空状态。
  4. 空间内新建会话、重命名会话、删除会话。
  5. 新建空间后直接进入；重命名、删除空间；删除当前空间回一级。
  6. 浏览器前进/后退、刷新、直接粘贴 `/spaces/:agentId/:spaceId/:sessionId` 均落到正确位置。
  7. 旧链接 `/chat/:agentId/:spaceSessionId` 跳转到空间页。
  8. 移动端：空间栏以抽屉打开，进入会话后抽屉关闭。
- 后端不改动，不新增后端测试。

## 风险与已知限制

- 聊天页仍需拉取空间列表用于分类，多一次轻量请求；空间接口只返回用户创建的空间，历史自动空间不会出现在空间页。
- 会话列表与空间列表分两次请求，极端情况下计数短暂不一致；创建/删除后主动刷新缓解。
- 若一个空间没有任何会话，二级页每次进入都会停留在空状态，不会自动建会话（避免误建）。
- 旧书签指向已删除空间时会逐级回退，不保留失效链接。
