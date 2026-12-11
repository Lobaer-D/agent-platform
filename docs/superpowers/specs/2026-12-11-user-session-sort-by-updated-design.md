# 用户端：会话按更新时间排序 — 设计

## 背景

用户端会话列表当前按**创建时间**倒序展示。用户在历史会话中继续对话时，该会话不会回到列表顶部，导致最近活跃的会话被新创建但已闲置的会话压在下面。

会话记录本身带有 `updated_at`：AgentScope 在每次回复落盘（`update_session_state`）以及会话配置变更（`upsert_session`）时刷新它。因此「按最后更新时间排序」可直接使用该字段。

现状：

- 后端 `agentscope`（外部 PyPI 依赖，`>=2.0.12,<2.1`）的 `list_sessions_page` 按 `created_at DESC` 返回。
- `user-web/src/pages/spaces/index.tsx` 已在本地按 `updated_at` 重排，但聊天页 `/chat` 直接使用后端顺序。
- 两个侧边栏的会话行时间均显示 `created_at`。
- 会话列表只在自动命名、团队变更等事件时刷新，普通回复结束不会刷新。

## 目标

1. 用户端所有会话列表按 `updated_at` 倒序排列。
2. 在历史会话中继续对话后，该会话移动到列表顶部。
3. 会话行内显示的时间改为「最后更新时间」，与排序依据一致。

## 非目标

- 不修改 `agentscope` 外部依赖或后端 API 的排序逻辑。
- 不新增数据库迁移或索引。
- 不改变「空间 / 临时 / 历史」分组规则与路由。
- 不引入分页（用户端当前一次性拉取全量列表）。

## 方案

在用户端数据层集中排序，而不是逐页面排序。

### 1. 集中排序（`user-web/src/hooks/useSessions.ts`）

`queryFn` 拿到 `res.sessions` 后按 `updated_at` 倒序排序：

- 主键：`updated_at` 降序（ISO 字符串可直接 `localeCompare`）。
- 兜底：`updated_at` 相同时按 `created_at` 降序，再按 `id` 降序，保证稳定。

这样 `/chat` 与 `/spaces` 共用同一份有序缓存；`spaces/index.tsx` 原有的局部排序变为冗余，删除以免两处规则漂移。

排序放在 `queryFn` 而非组件 `useMemo`，使 `refetch()` 返回的数组本身也是有序的（`ChatViewport` 会直接消费其返回值）。

### 2. 行内时间显示

- `user-web/src/components/session/SessionGroup.tsx`：徽标时间 `created_at` → `updated_at`。
- `user-web/src/components/space/SpaceSidebar.tsx`：徽标时间 `created_at` → `updated_at`。

### 3. 回复结束后刷新列表

`user-web/src/pages/chat/ChatViewport.tsx` 中「回复结束（`phase` 由非 `idle` 变为 `idle`）」的 effect 目前只刷新工作区状态，追加 `refetchSessions()`：

- 回复落盘会刷新后端 `updated_at`，刷新后列表按新时间重排，当前会话置顶。
- 共享的 react-query 缓存使外层侧边栏同步更新。
- 团队成员（钻入成员会话）场景下，外层列表由已有的 `onSessionsChanged` 负责刷新，保持不变。

## 数据流

```
用户发送消息 → 后端回复落盘（updated_at 刷新）
            → 前端 phase 变为 idle
            → refetchSessions() 重新拉取
            → queryFn 按 updated_at 排序
            → 侧边栏重排，当前会话置顶
```

## 边界情况

- **重命名会话**：配置变更同样刷新 `updated_at`，会话会置顶。视为一次「更新」，与需求一致。
- **首次创建会话**：`created_at == updated_at`，行为不变。
- **后台/定时任务写入会话**：`updated_at` 刷新后，下一次刷新列表时置顶，符合「最近活跃」语义。
- **回复仍在进行**：落盘发生在回复结束，列表在回复完成后才重排；运行中的会话不会提前跳位。

## 验证

- `cd user-web && npm run build`（`tsc -b` + `vite build`）通过。
- `cd user-web && npm run lint` 通过。
- 手动验证：
  1. 在一条较早的历史会话中发送消息，回复完成后该会话移动到列表顶部。
  2. 会话行时间显示为本次更新时间。
  3. `/chat` 与 `/spaces` 两个入口排序一致。
