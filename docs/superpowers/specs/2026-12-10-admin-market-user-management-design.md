# 管理端用户 / MCP 市场 / 技能市场增强 — 设计

## 背景

管理端三个页面目前只覆盖了"创建 + 删除"的最小闭环：

- **用户管理**：`PATCH /api/admin/users/{id}` 已支持改显示名、角色、状态，但前端只有"启用/禁用"，没有编辑入口；`DELETE` 实际是禁用，没有真正的删除。
- **MCP 市场**：只有列表、手动添加、从 Hub 安装、移除。看不到某个 MCP 提供了哪些工具，也无法在不建智能体的情况下验证配置是否可用。
- **技能市场**：只有列表、上传、从社区安装、移除。看不到压缩包内部文件，上传错了只能删掉重建。

本次在不改变"市场 = 模板库"语义的前提下，补齐编辑、详情、调用测试与重新上传。

## 目标

1. 用户管理增加**编辑**与**硬删除**（带安全护栏）。
2. MCP 市场增加**编辑**、**详情**（配置 + 全部工具）、**工具调用测试**、**手动同步**。
3. 技能市场增加**编辑**、**详情**（压缩包内文件树与文本预览）、**自己上传的技能重新上传**、**手动同步**。
4. 保持现有"绑定即复制"的语义：编辑市场条目默认不影响已绑定智能体，只有显式点"同步"才更新。

## 非目标

- 不做编辑自动传播。
- 不做 MCP 连接池或常驻进程。
- 不做技能文件下载、在线编辑压缩包内容。
- 不做批量编辑/批量删除。
- 不新增数据库表或列。

---

## 总体方案

| 层 | 改动 |
|---|---|
| 后端 | `api/admin_users.py`：硬删除与编辑护栏；`api/admin_market.py`：详情、编辑、工具列表、工具调用、文件浏览、重新上传、同步 |
| 数据 | `AgentPreset` 增加 `mcp_market_refs: dict[str, str]`；`PresetSkill` 增加 `market_id: str`。均为可选默认值，旧数据自动兼容 |
| 前端 | 新增 `MarketMCPDrawer`、`MarketSkillDrawer`、`JsonSchemaForm`；`UsersPage` 增加编辑/删除 |
| 绑定 | 从市场绑定时记录 `market_id`，供同步精确匹配；旧数据按名称兜底 |

### 技术路线取舍

**MCP 工具列表与调用测试采用"临时连接"**：每次请求从市场配置构造 `MCPClient`，`connect()` → 操作 → `finally close()`。相比常驻连接池：

- 优点：无进程泄漏、无跨请求状态、实现和测试都简单。
- 缺点：stdio MCP（如 `npx`）冷启动较慢。用 60 秒工具列表缓存 + 前端加载态缓解；调用测试本身需要真实执行，缓存意义不大。

不采用"借道智能体工作区"的方案：它依赖沙箱、路径与权限上下文，和"验证市场条目本身"的目标不一致。

### 同步的匹配规则

绑定市场条目时写入引用：

- MCP：`preset.mcp_market_refs[mcp_name] = market_id`。
- 技能：`PresetSkill.market_id = market_id`。

同步时优先按 `market_id` 匹配；旧 preset 没有该字段时，退回按名称匹配（`mcp.name == market.name` / `skill.name == market.name`）。重命名市场条目后，旧数据若没有 `market_id` 将无法匹配，这是已知限制，界面提示"旧绑定可能需要重新绑定"。

---

## 数据契约

### AgentPreset 扩展

```python
class AgentPreset(BaseModel):
    ...
    mcps: list[MCPClient] = Field(default_factory=list)
    # MCP 名称 -> 市场条目 id；用于手动同步。
    mcp_market_refs: dict[str, str] = Field(default_factory=dict)
    skills: list[PresetSkill] = Field(default_factory=list)


class PresetSkill(BaseModel):
    ...
    market_id: str = ""
```

`load_preset()` 对缺失字段使用默认值，无需迁移。

### 绑定写入

- `POST /api/admin/agents/{agent_id}/mcps/from-market`：追加 MCP 后写入 `mcp_market_refs[name] = market.id`。
- `DELETE /api/admin/agents/{agent_id}/mcps/{name}`：同时删除对应 ref。
- `POST /api/admin/agents/{agent_id}/skills/from-market`：`PresetSkill(..., market_id=market.id)`。

---

## 用户管理

### 编辑

复用 `PATCH /api/admin/users/{user_id}`，前端新增 Modal：

- 字段：显示名、角色（admin/user）、状态（active/disabled）。
- 用户名只读展示。
- 新增护栏：不能把**自己**从 admin 降为 user；不能禁用/降级**最后一个启用的管理员**。
- 保存成功后就地更新行，不整表刷新。

### 删除（硬删除）

`DELETE /api/admin/users/{user_id}` 改为真正删除用户。前端"禁用"继续走 `PATCH`，不受影响。

**护栏**（命中任一返回 400/409）：

1. 不能删除自己。
2. 不能删除最后一个启用的管理员。
3. 名下仍有智能体（`storage.list_agents(user_id)` 非空）时拒绝，提示先删除或转移智能体。
4. 名下仍有知识库（`storage.list_knowledge_bases(user_id)` 非空）时拒绝，提示先删除知识库（知识库还涉及向量集合清理，不在本接口内做）。

**清理顺序**：

1. 枚举该用户的智能体分配（`AgentAssignment.user_id`）。
2. 对每个被分配的 agent 调 `storage.list_sessions(user_id, agent_id)`，逐个 `storage.delete_session(...)`。
3. 删除平台表记录：`agent_assignments`（外键）、`platform_spaces`、`platform_sandbox_assignments`、`trace_messages`（按该用户 trace session id）、`trace_sessions`、`users`。
4. 通过 storage 删除个人凭据与语音档案（`list_credentials` / `delete_credential`、`list_voice_profiles` / `delete_voice_profile`）。
5. 写审计 `user.delete`，detail 包含用户名、角色、清理计数。

平台表删除放在同一个事务；storage 删除在提交前完成，失败则返回 500 并保留用户，允许重试（删除操作幂等）。

**前端交互**：

- 操作列改为"分配智能体" + "更多"下拉（编辑 / 重置密码 / 启用禁用 / 删除）。
- 删除使用独立 Modal，要求输入用户名确认；文案写明"不可恢复，会话与轨迹一并删除"。

---

## MCP 市场

### 详情 Drawer

点击行或名称打开，宽度 880px，三个 Tab。

**概览**

- 名称、来源、描述、加入/更新时间、绑定智能体数量。
- 配置按 `type` / `command` / `url` / `args` 展示。
- `env` 值与 `headers` 值默认显示 `••••`，点"显示"展开明文；编辑表单始终回填明文。

**工具**

- 打开时自动请求工具列表。
- 每个工具展示：名称、描述、只读标记、`inputSchema`（折叠）。
- 顶部"刷新"按钮带 `refresh=true`，绕过缓存。
- 连接失败显示 `Alert` + "重试"，保留已有工具列表。

**调用测试**

- 工具下拉来自工具列表；每个工具也可从工具 Tab 点"去测试"跳转并预选。
- 参数区两种模式：
  - **自动表单**：按 `inputSchema.properties` 生成顶层字段；`required` 标必填；支持 string（enum 用 Select）、number/integer、boolean；object/array 退化为该字段的 JSON 文本框。
  - **原始 JSON**：整个参数对象的文本框。
  - 切换模式时校验并同步；JSON 解析失败阻止切换并提示。
- 执行按钮显示 loading；结果区展示耗时、成功/失败、返回内容（文本或格式化 JSON），超过 256KB 截断并提示。

### 编辑

Modal 字段：名称、描述、配置 JSON。

- 保存前用 `MCPClient.model_validate` 校验配置；名称做唯一性检查。
- 名称写入 `config.name`，保持一致。
- `source` / `hub_id` / `card_id` / `version` 保持不变。
- 工具缓存键包含 `updated_at`，编辑提交后自然失效。

### 同步

详情页"同步到已绑定智能体"按钮：

- 确认框显示 `bound_agents` 数量与"仅更新配置，运行中的会话下次访问生效"。
- 后端扫描全部 `AgentSettings`，按 `market_id` / 名称匹配，替换 MCP 配置并保留智能体本地名称。
- 返回 `{updated_agents, updated_mcps}`；前端 `message.success` 显示结果。
- 写审计 `market.mcp.sync`。

### 接口

```
GET    /api/admin/market/mcps/{id}                    详情（含 bound_agents）
PUT    /api/admin/market/mcps/{id}                    编辑
GET    /api/admin/market/mcps/{id}/tools?refresh=     列工具
POST   /api/admin/market/mcps/{id}/tools/{name}/call  调用测试
POST   /api/admin/market/mcps/{id}/sync               同步
```

**工具列表响应**

```json
{
  "tools": [
    {
      "name": "city_get_air_quality_data",
      "description": "...",
      "input_schema": {"type": "object", "properties": {}, "required": []},
      "read_only": true,
      "enabled": true
    }
  ],
  "error": null,
  "cached": false
}
```

**调用测试请求/响应**

```json
// POST body
{"arguments": {"citycode": "13010000"}}

// 200
{
  "ok": true,
  "elapsed_ms": 812,
  "content": [{"type": "text", "text": "..."}],
  "error": null
}
```

工具执行失败（MCP 返回 `is_error`）仍返回 200，`ok=false` 并把错误文本放入 `error`；连接失败也返回 200 + `error`，便于前端就地展示。

`content` 为 MCP 返回的内容块数组：文本块保留 `{type: "text", text}`，其他块尽量 `model_dump(mode="json")`，无法序列化时回退为字符串。

### 连接与缓存

- 后端提供 `_mcp_session(config)` 异步上下文管理器（`@asynccontextmanager`），负责 `connect` / `close`，测试可 monkeypatch。
- 连接超时 30 秒；调用超时取 `execution_timeout`，否则 60 秒。
- 工具列表缓存键 `(market_id, updated_at)`，TTL 60 秒，进程内字典；多副本部署时各自缓存，可接受。
- 调用测试不复用缓存，每次真实连接。

---

## 技能市场

### 详情 Drawer

点击行或名称打开，宽度 880px，两个 Tab。

**概览**

- 名称、来源、版本、描述、压缩包格式、压缩包大小、文件数、绑定智能体数量。

**文件**

- 左侧文件树（由扁平路径构建），右侧文本预览。
- 文本文件：UTF-8 解码，单文件超过 256KB 截断并提示。
- 二进制文件（含 NUL 或解码失败）：只显示类型/大小，不展示内容。
- 文件树加载失败显示 `Alert` + 重试。

### 编辑

Modal 改名称、描述。所有来源都可编辑；名称唯一性检查。

### 重新上传

仅 `source == "upload"` 显示。

- Modal 选择一个压缩包。
- 后端校验格式与 `SKILL.md`，写入新文件，更新 `archive_path` / `fmt`，名称不变。
- 提交成功后删除旧压缩包；失效预览缓存。
- 写审计 `market.skill.reupload`。

### 同步

与 MCP 同步一致：

- 按 `market_id`（旧数据按名称）匹配 preset 中的技能。
- 把市场压缩包复制到该 preset 的 `preset-skills/` 下，更新 `archive_path` / `fmt` / `market_id`，保留本地名称。
- 提交后删除旧文件；返回 `{updated_agents, updated_skills}`。
- 提示"下次会话生效"；写审计 `market.skill.sync`。

### 接口

```
GET  /api/admin/market/skills/{id}                    详情（含 bound_agents）
PUT  /api/admin/market/skills/{id}                    编辑
GET  /api/admin/market/skills/{id}/files              文件树
GET  /api/admin/market/skills/{id}/file?path=...      单文件内容
POST /api/admin/market/skills/{id}/reupload           重新上传（multipart）
POST /api/admin/market/skills/{id}/sync               同步
```

**文件树响应**

```json
{
  "files": [
    {"path": "SKILL.md", "size": 1024, "is_dir": false},
    {"path": "scripts", "size": 0, "is_dir": true},
    {"path": "scripts/run.py", "size": 2048, "is_dir": false}
  ],
  "total_bytes": 3072,
  "error": null
}
```

**文件内容响应**

```json
{
  "path": "SKILL.md",
  "size": 1024,
  "truncated": false,
  "binary": false,
  "content": "# ..."
}
```

### 解压与安全

- 复用 `workspace/preparation.py` 的 `_extract_archive` / `_safe_member_path`，抽到共享模块或在市场模块内复制同等逻辑。
- 预览解压上限 100MB、文件数上限 2000，防止压缩包炸弹。
- 解压到 `data_dir/market-skill-preview/{skill_id}/`，按压缩包 mtime 判断是否复用；重新上传/删除时清理。
- 读取时对 `path` 做 `resolve()` 并确认仍在预览根目录内，拒绝 `..`、绝对路径和符号链接。
- 不支持下载。

---

## 前端结构

### 新增文件

- `admin-web/src/components/MarketMCPDrawer.tsx`
- `admin-web/src/components/MarketSkillDrawer.tsx`
- `admin-web/src/components/JsonSchemaForm.tsx`

### 修改文件

- `admin-web/src/pages/UsersPage.tsx`：编辑 Modal、删除 Modal、操作列改为"更多"下拉。
- `admin-web/src/pages/MarketMCPPage.tsx`：行点击打开 Drawer；操作列增加编辑；详情/同步入口。
- `admin-web/src/pages/MarketSkillsPage.tsx`：行点击打开 Drawer；操作列增加编辑/重新上传；详情/同步入口。

### 设计约束

遵循 `design-system/agent-platform/MASTER.md` 与 `pages/admin-users-agents.md`：

- 操作列最多 2 个直接按钮，其余进"更多"。
- 危险操作红色按钮 + 二次确认；确认框取消在左、危险在右。
- 表格行 48px，长文本 `ellipsis`，时间统一 `formatDateTime`。
- 表单字段有可见 label，blur 校验，提交防重。
- 加载失败用 `Alert` + 重试，不静默 toast。
- 图标按钮补 `aria-label`；Drawer 关闭后焦点回到触发元素。

---

## 错误处理

| 场景 | 行为 |
|---|---|
| MCP 连接失败 | 工具列表/调用返回 200 + `error`，Drawer 内 `Alert`，可重试 |
| MCP 配置非法 | 编辑保存返回 400，表单就地提示 |
| 工具参数 JSON 非法 | 前端阻止提交并提示；后端再次校验必须是对象 |
| 工具返回超大结果 | 序列化后截断到 256KB，响应带 `truncated` |
| 技能压缩包非法 | 400，提示缺少 `SKILL.md` 或格式不支持 |
| 技能文件路径越界 | 400，拒绝读取 |
| 同步时市场文件丢失 | 400，提示重新上传/安装 |
| 删除用户命中护栏 | 400/409，说明原因 |

所有新接口沿用 `require_admin`。编辑、重新上传、同步、删除用户均写 `platform_audit_logs`，动作名分别为：

- `user.delete`
- `market.mcp.update` / `market.mcp.sync`
- `market.skill.update` / `market.skill.reupload` / `market.skill.sync`

---

## 测试

### 后端

`backend/tests/test_admin_users.py`

- 编辑显示名/角色/状态成功。
- 不能把自己降级；不能禁用/降级最后一个管理员。
- 硬删除普通用户：用户、分配、会话、空间、沙箱分配、轨迹均清理。
- 护栏：删自己、删最后一个管理员、删名下仍有智能体的账号均失败。

`backend/tests/test_admin_market.py`

- MCP 详情、编辑（名称唯一、配置校验）。
- 工具列表与调用测试：monkeypatch `_mcp_session` 返回假客户端，覆盖成功、连接失败、工具报错、结果截断。
- 技能文件树、文本预览、二进制识别、路径穿越拒绝。
- 重新上传：仅 upload 来源可重传；非法压缩包拒绝；旧文件被删除。
- 同步：按 `market_id` 与名称兜底两种匹配；返回计数；preset 被更新。

### 前端

- `admin-web` 执行 `npm run build`（`tsc --noEmit && vite build`）。
- 手动链路：
  1. 用户：编辑角色 → 删除普通用户（输入用户名确认）→ 列表消失。
  2. MCP：打开详情 → 工具加载 → 选工具填参数执行 → 看到返回；编辑配置 → 保存 → 再打开生效。
  3. 技能：打开详情 → 浏览 `SKILL.md` → 重新上传新压缩包 → 文件内容变化。
  4. 同步：编辑市场条目 → 点同步 → 提示更新数量。

---

## 验收清单

- [ ] 用户可编辑显示名/角色/状态，自己与最后一个管理员受保护
- [ ] 用户可硬删除，护栏与清理符合上述规则
- [ ] MCP 详情能列出全部工具，连接失败可重试
- [ ] MCP 工具可用自动表单或 JSON 调用并看到结果/错误/耗时
- [ ] MCP 可编辑、可手动同步
- [ ] 技能详情能浏览文件树与文本内容，二进制有明确提示
- [ ] 上传来源的技能可重新上传，Hub 来源不显示该入口
- [ ] 技能可编辑、可手动同步
- [ ] 所有新接口仅管理员可用，敏感配置默认脱敏
- [ ] `npm run build` 与后端测试通过

## 风险与已知限制

- stdio MCP 冷启动可能较慢（`npx` 首次下载），首次打开工具 Tab 需要等待；超时 30 秒。
- 工具列表缓存为进程内缓存，多副本部署时可能短暂不一致。
- 旧 preset 没有 `market_id`，市场条目重命名后无法按名称兜底同步，需要重新绑定。
- 同步只改 preset，不直接改运行中的工作区；技能在下次会话访问时重新安装。
- 硬删除用户涉及多个存储 API，极端情况下可能部分清理失败；接口返回错误并允许重试。
