# 工作区 / 沙箱 / 会话运行时：现状、WeKnora 对比与按需沙箱设计

> 更新时间：2026-12-08
> 适用代码：`backend/src/agent_platform`
> 参考源码：`.tmp/repos/WeKnora`（仅本地调研用，不提交）
> 关联文档：[沙箱运行时优化](sandbox-runtime-optimization.md)、[OpenSandbox 使用教程](opensandbox-sandbox-usage.md)

## 0. 结论先行

- **my_agent 当前是“完整沙箱工作区”**：只要智能体预设里声明了 MCP 或技能，第一次访问工作区就会创建沙箱、启动 gateway、拉起 MCP、安装技能，然后才能构造第一轮模型请求。`SANDBOX_LAZY_CREATE` 只对“没有任何 MCP/技能”的预设生效。
- **WeKnora 是“宿主 Agent + 按需沙箱工具”的混合架构**：Agent 主循环、MCP 客户端、技能管理都在 WeKnora 宿主进程；只有 shell 和沙箱文件操作按需调用沙箱。沙箱在第一次真正执行沙箱工具时才创建，不是会话创建时。
- **my_agent 已实现 `hybrid` 模式（参考 WeKnora）**：MCP、技能、Agent 主循环留在 backend；内置文件/Shell 工具绑定懒加载沙箱，第一次调用时才创建。纯聊天首轮不再等待沙箱。
- **进一步可做 `on_demand`**：文件读写也留在本地，只有 `Bash` / 代码执行创建沙箱。按“工具操作”判断，而不是按用户话术判断。后端与沙箱共享同一个数据卷，可以通过路径同构做到零拷贝。

---

## 1. 三个运行时对象

| 对象 | 是什么 | 当前实现 |
| --- | --- | --- |
| 会话 Session | 一条聊天记录 + 模型/知识库配置 + 历史 + 绑定的 `workspace_id` | AgentScope session，存 `sessions` 表 |
| 工作区 Workspace | 文件目录 + 工具/技能/MCP 的装配单元，提供 `workdir`、`list_tools()`、MCP/技能接口 | `SpacedLocalWorkspaceManager`（本地）或 `PlatformOpenSandboxWorkspaceManager`（沙箱） |
| 沙箱 Sandbox | 工作区背后的隔离容器，挂载数据卷，提供 shell、gateway、MCP 进程 | OpenSandbox 容器，`/workspace/<user>/<workspace>` |

`workspace_id` 规则（`workspace/manager.py`）：

- 空间会话：`workspace_id = space_id`
- `per_user` 临时会话：`_shared`
- `per_session` 临时会话：`tmp_<session_id>`

---

## 2. my_agent 当前时序：从创建会话到“你好”返回

以空间会话、`SANDBOX_BACKEND=opensandbox` 为例：

1. **`POST /api/agents/{agent}/sessions`**（`api/user_agents.py`）
   - 校验空间权限、加载管理员预设。
   - 计算 `workspace_id = space_id`。
   - 只写 session 记录（模型、知识库、`workspace_id`），**不创建目录、不创建沙箱**。
   - 调用 `schedule_prewarm()`；空间会话 `workspace_id != "_shared"`，直接返回，不预热。

2. **打开会话页 / 发第一条消息**
   - 前端请求 `/workspace/status`、`/workspace/mcp`、`/workspace/skill`；聊天服务构造这一轮 Agent 时也会调用 `get_workspace()`（上游 `agentscope/app/_service/_chat.py`）。

3. **`manager.get_workspace()`**（`workspace/sandbox/workspace.py`）
   - 创建后端侧目录和缓存子目录。
   - 查缓存，没有则构造一个**冷态**的 `MountedOpenSandboxWorkspace`，内置工具绑定 `LazyOpenSandboxBackend`。
   - 冷态探活是 no-op。
   - 写 assignment 记录（`state=cold`）。
   - 调用 `WorkspacePreparer.ensure()`。

4. **`WorkspacePreparer.ensure()`**（`workspace/preparation.py`）
   - 读取预设。
   - **预设里没有 MCP 也没有技能**：直接返回，工作区保持冷态——这是 `SANDBOX_LAZY_CREATE` 真正生效的场景。
   - **只要有一个 MCP 或技能**：调用 `workspace.ensure_initialized()`。

5. **`ensure_initialized()`**（`workspace/sandbox/workspace.py`）
   - Redis 租约 → 准入控制 → `Sandbox.create()` → 等容器就绪 → 启动 gateway。
   - assignment 变 `running`，写续期时间。
   - 实测日志：`02:23:48 → 02:24:00`，约 **12 秒**。

6. **`apply_preset()`**（`workspace/preparation.py`）
   - 通过 gateway 在沙箱里 `add_mcp()`，启动 `mcp-amap`。
   - 安装技能：优先直接在共享卷上解压 + 硬链接，失败才走 gateway。

7. **构造本轮 Agent 与工具**（上游 `_toolkit.py`）
   - `workspace.list_tools()` → Bash / Read / Write / Glob / Grep / Edit。
   - `list_mcps()` → 从沙箱 gateway 取工具 schema。
   - `list_skills()` → 从沙箱目录取技能。
   - 这些是**发给模型的请求的一部分**，必须先完成。

8. **第一次 LLM 调用**——到这里“你好”才真正开始生成。

### 为什么“你好”也要等

该智能体的预设里正好有 1 个 MCP（`amap-maps`）和 1 个技能，导致第 5、6 步被强制触发。`LAZY_CREATE` 的语义只是“没有工具预设时不建沙箱”，不是“任何消息都能先回答”。

空间会话没有被预热，所以这 12 秒完整落在首次访问上；`per_user` 临时会话的 `_shared` 至少有后台预热兜底。

另外，打开会话页时的 `/workspace/status`、`/workspace/mcp`、`/workspace/skill` 也会走 `get_workspace`，所以准备可能在用户发消息之前就已经开始。

---

## 3. WeKnora 是怎么实现的

### 3.1 架构定位：混合，不是纯沙箱工作区

WeKnora 的 Agent 主循环运行在 WeKnora 宿主进程中，不在沙箱里：

| 能力 | 运行位置 | 依据 |
| --- | --- | --- |
| LLM 主循环 / 工具调度 | WeKnora 宿主进程 | `internal/agent/engine.go`、`internal/agent/act.go` |
| MCP 客户端与工具 | WeKnora 宿主进程 | `internal/mcp/client.go`、`internal/mcp/manager.go`，工具注册在 `internal/agent/tools/mcp_*` |
| 技能管理 / 技能描述 | 宿主进程 + 租户技能目录 | `internal/agent/skills/manager.go` |
| 技能脚本执行 | 沙箱 | 通过 `sandbox.Manager.Execute`，注入 `WEKNORA_SKILL_OUTPUT_DIR` 等 |
| Shell | 沙箱 | `shell_exec`，`internal/agent/tools/definitions.go` 明确注释“命令不会在 WeKnora 主机运行” |
| 沙箱文件读/写/列目录 | 沙箱 | `read_file` 的 workspace 分支、`list_sandbox_files`、`write_sandbox_file`、`edit_sandbox_file` |

所以它既不是“所有东西都在沙箱里”，也不是“本地工作区”：

- **Agent、MCP、技能定义在宿主**；
- **shell 和沙箱文件操作必须在沙箱**；
- 工具是否注册由能力/配置决定，不是由“沙箱是否已经启动”决定。

### 3.2 沙箱是“首次执行时才创建”

`SessionBoundManager.Execute`（`internal/sandbox/session_manager.go:357`）的行为：

- `SessionID` 为空：走临时沙箱，执行完即销毁。
- `SessionID` 非空：`scope()` → 准入 → `resolveScope()`，**惰性解析或创建该会话的持久沙箱**，再在绑定句柄上执行。
- 会话创建时只写会话记录；`BoundSandboxID`（`internal/handler/session/agent_stream_handler.go`）明确“不 provisioning”，没有沙箱就返回 `ok=false`。
- 因此：用户第一轮只聊天、不调用 shell / 沙箱文件工具时，**不会创建沙箱**。

### 3.3 生命周期与多副本

- **绑定**：`internal/sandbox/session_binding.go`，Redis（生产）/ 内存（测试、单进程）。
- **分配**：`internal/sandbox/allocation/`、`internal/application/service/sandboxalloc/`，包含 `Place / Lookup / Retire`、machine digest、retention、GC。
- **并发**：分布式生命周期锁 + admission，多个 WeKnora 副本不会为同一会话创建两个沙箱。
- **忙闲**：`keepalive.go`、`docker_idle_sweeper.go`；Cube/E2B 由 provider 自己回收空闲实例，Docker 由 WeKnora 按活动标记清扫。
- **共享机器**：除了“每会话一个沙箱”，还支持 `UserSandboxBindingVersion = 2` 的“用户共享机器”，同一用户的多个会话可以复用一台机器，但绑定和租约仍然按会话管理。
- **回收**：`orphan_reaper.go`、`allocation/retention.go`。
- **多后端**：Cube、E2B、Docker；桌面版还有 `internal/localsandbox`（macOS Seatbelt / Windows job 对象），它仍然是“沙箱后端”，不是本地工作区。

### 3.4 和 my_agent 的关键差异

| 维度 | my_agent 当前 | WeKnora |
| --- | --- | --- |
| Agent 主循环 | backend 进程 | 宿主进程 |
| MCP | 沙箱 gateway 内 | 宿主进程 |
| 技能定义 | 沙箱目录 | 宿主 + 租户技能目录 |
| 文件读写 | 沙箱 backend | 沙箱（workspace 范围） |
| Shell | 沙箱 | 沙箱 |
| 沙箱创建时机 | 预设含工具时，首次访问即创建 | 第一次调用沙箱工具时创建 |
| 沙箱未创建时首轮聊天 | 有工具时不能 | 可以 |
| 多副本 | Redis 创建租约 | Redis 绑定 + 分布式生命周期锁 |
| 共享模式 | `per_user` 的 `_shared` | 每会话或用户共享机器 |

**结论：WeKnora 是“宿主 Agent + 按需沙箱工具”的混合架构。它把“需要沙箱”的判断放在工具层，不在消息层。**

### 3.5 my_agent 能否按 WeKnora 的方式实现

**可以。** 目标形态是把“工具加载”和“沙箱创建”解耦：

| 项目 | 当前 my_agent | 按 WeKnora 改造后 |
| --- | --- | --- |
| Agent 主循环 | backend 进程 | backend 进程（不变） |
| MCP | 沙箱 gateway 内 | backend 进程（本地 MCP 客户端） |
| 技能定义 / 技能文件 | 沙箱目录 | backend 本地目录 + 共享卷 |
| 技能脚本执行 | 沙箱 | 沙箱（通过 Bash） |
| Read / Write / Edit / Glob / Grep | 沙箱（但首次访问已提前初始化） | 沙箱，**第一次文件工具调用时才初始化** |
| Bash | 沙箱 | 沙箱，第一次调用时初始化 |
| 沙箱创建时机 | 预设含 MCP/技能时，首次 `get_workspace` 就创建 | 第一次真正调用文件/shell 工具时创建 |
| gateway | 必需 | 不需要（MCP 已在宿主） |
| 挂载路径 | `/workspace/<user>/<ws>` | 与后端同路径，路径同构 |
| 首轮“你好” | 有工具时等待 10–30 秒 | 不创建沙箱，1–2 秒 |

具体改造点：

1. **新增 `HybridWorkspace(LocalWorkspace)`**
   - `initialize()` 只做本地目录、MCP 声明、技能目录初始化，不创建沙箱。
   - `add_mcp` / `list_skills` 走 `LocalWorkspace` 的本地实现。
   - 覆盖 `get_backend()` / `list_tools()`，把内置工具绑定到 `LazySandboxBackend`。
2. **抽出 `SandboxExecutor`**
   - 从现有 `MountedOpenSandboxWorkspace` 中抽出沙箱的 create / resume / pause / kill / renew / exec / read / write。
   - 继续复用 assignment、租约、准入、reaper、metrics、镜像滚动。
3. **`WorkspacePreparer` 不再调用 `ensure_initialized()`**
   - 预设含 MCP/技能时，只做本地安装，不创建容器。
   - 首次工具调用由 `LazySandboxBackend` 负责创建沙箱。
4. **沙箱挂载改为路径同构**
   - 卷的 `workspaces/<user>` 挂到 `/app/data/workspaces/<user>`，与 backend 看到的路径一致。
   - `workdir`、Bash 的 `cwd`、Read/Write 的绝对路径在本地和沙箱中都成立，不需要路径翻译。
5. **后端镜像需要包含 MCP 命令**
   - 当前 `docker/backend.Dockerfile` 已预装 `mcp-amap`，与沙箱镜像一致；以后新增的宿主侧 MCP 也要同步到 backend 镜像。
6. **加开关**
   - `SANDBOX_RUNTIME_MODE=full|hybrid`，默认 `full`；`hybrid` 即按 WeKnora 思路实现的“宿主 Agent + 按需沙箱工具”模式。
   - `hybrid` 要求 `SANDBOX_MOUNT_MODE=pvc`，以保证 backend 与沙箱路径同构；远程 / `host` 挂载保留 `full` 模式。

首轮效果：

```text
首次访问
  ├─ 本地初始化工作区 + 安装 MCP/技能（1–2 秒）
  └─ 不创建沙箱

“你好” → 直接回答

第一次 Read / Write / Bash
  ├─ 创建沙箱（几秒，无 gateway/MCP）
  └─ 执行工具；之后复用，空闲 TTL 后 pause
```

### 3.6 已实现：`SANDBOX_RUNTIME_MODE=hybrid`

当前代码已经落地了 3.5 的 `hybrid` 模式（参数名不再使用 WeKnora）：

| 项目 | 实现 |
| --- | --- |
| 开关 | `SANDBOX_RUNTIME_MODE=full`（默认）/ `hybrid` |
| 工作区类 | `workspace/sandbox/hybrid.py` 的 `HybridOpenSandboxWorkspace(LocalWorkspace)` |
| MCP / 技能 | 本地 `LocalWorkspace` 实现，backend 进程内启动 MCP；技能直接写共享卷 |
| 内置工具 | `list_tools()` 绑定 `LazySandboxBackend`，第一次真实 I/O 才创建沙箱 |
| 沙箱内容 | 仅容器 + execd + 卷挂载；不启动 gateway，不安装 MCP/技能 |
| 挂载 | 用户卷 `workspaces/<user>` → backend 同一路径 `<WORKSPACE_DIR>/<user>`，`workdir` 两边一致 |
| 生命周期 | 复用 assignment、Redis 租约、准入、TTL pause、reaper、镜像滚动、指标 |
| 预暖 | `hybrid` 模式禁用，避免会话创建后又提前建沙箱 |
| 文件抽屉 | 仍由 backend 本地读取（路径守卫限制在用户根） |

约束：`hybrid` 只支持 `pvc` 挂载；如果同一 `workspace_id` 之前有 `full` 模式沙箱，会因元数据标记不同而重新创建，不会错误地复用一个挂载路径不兼容的旧沙箱。

限制与风险：

- **文件工具也会触发沙箱**（和 WeKnora 一样）。如果希望“连文件浏览、文件读写都不建沙箱”，需要第 4 节的 `on_demand` 变体（尚未实现）。
- MCP 在 backend 进程运行，视为管理员预设可信；用户自带 MCP 需要另行隔离。
- 只适用于 backend 与沙箱共享卷且路径可对齐的部署（本机 Docker + pvc）；远端沙箱保留完整沙箱模式。
- 第一次文件/shell 工具调用仍要等沙箱启动，但通常只有几秒，且不再包含 gateway 和 MCP 启动。

---

## 4. 建议 my_agent 采用的方案：本地工作区 + exec-only 沙箱

### 4.1 核心原则

不要做“这句话需不需要沙箱”的语义判断（不可靠）。工具调用本身就是最好的判断依据：

| 操作 | 在哪执行 | 是否启动沙箱 |
| --- | --- | --- |
| MCP 工具调用 | 后端进程（本地） | 否 |
| 技能加载 / 读取 | 本地工作区目录 | 否 |
| Read / Write / Edit / Glob / Grep | 后端本地文件系统（限定在用户工作区） | 否 |
| Bash / 代码执行 | 沙箱容器 | **是，第一次调用时启动** |

### 4.2 结构

把工作区从“沙箱工作区”改成“混合工作区”：

```text
HybridWorkspace(LocalWorkspace)
├── workdir        = /app/data/workspaces/<user>/<workspace>
├── MCP / 技能      = 本地进程 + 本地目录（首次访问 1–2 秒完成）
└── HybridBackend
    ├── read_file / write_file / glob / grep / stat → ConfinedLocalBackend
    └── exec_shell → 懒加载的 SandboxExecutor
```

关键点：

1. **文件已经在共享卷上**。沙箱挂载时不要再挂 `/workspace`，而是把卷的 `workspaces/<user>` 挂到 **`/app/data/workspaces/<user>`**，与后端看到的绝对路径完全一致。这样：
   - 本地写入的文件，沙箱第一次启动就能看到；
   - 不需要拷贝、同步、路径翻译；
   - 系统提示里的工作目录、Bash 的 `cwd`、Read/Write 的绝对路径在本地和沙箱里都成立。
2. **MCP 不走沙箱 gateway**，直接在 backend 里启动。工具 schema 首轮就完整，模型不会“第一轮没有工具”。
3. **沙箱退化成“执行器”**：只需要容器 + execd + 卷挂载，不再需要 gateway、MCP、技能安装，启动会明显快于现在的 12 秒（通常几秒）。
4. **会话 / 工作区 / 沙箱生命周期全部保留**：assignment、租约、准入、TTL pause、reaper、镜像滚动都可以复用，只是状态从 `cold → running` 变成 `local → initializing → running`。

### 4.3 首条消息的实际过程

```text
创建空间会话
  └─ 只写 session 记录

首次访问
  ├─ LocalWorkspace.initialize()
  ├─ 本地安装 MCP（~1s）和技能（硬链接，~1s）
  └─ 不创建容器

“你好”
  ├─ 构造工具清单：Bash/Read/Write + 本地 MCP + 技能
  ├─ 模型直接回答          ← 1–2 秒
  └─ 若调用 Read/Write/Grep → 本地执行，仍无沙箱

“帮我写个 Python 脚本并运行”
  ├─ Write → 本地写入共享卷
  └─ Bash → 首次 exec_shell
       ├─ 创建沙箱（挂载路径与本地一致）
       ├─ 直接把刚写的文件跑起来
       └─ 后续命令复用；空闲 TTL 后 pause
```

### 4.4 安全边界

1. **本地文件操作必须做路径限制**：`ConfinedLocalBackend` 对 `read_file` / `write_file` 等做 `realpath` 校验，只允许用户自己的工作区（以及必要的会话目录），拒绝 `/app/.env`、`/app/data/platform.db` 这类路径。否则提示注入可以直接读后端密钥。
2. **MCP 是管理员预设，视为可信**。它运行在 backend 进程里，能访问网络和后端环境；如果以后要支持用户自带 MCP，就必须把 MCP 也放进沙箱。
3. **Bash 永远不在 backend 本地执行**，这是隔离的核心；沙箱只承担执行风险。
4. 远程 / `host` 模式无法保证路径同构，建议这些部署继续使用“完整沙箱模式”，或额外实现路径翻译。

### 4.5 为什么 my_agent 可以比 WeKnora 更进一步

WeKnora 的沙箱通常是 Cube / E2B 这类远端环境，宿主机看不到沙箱文件系统，所以文件操作也必须走沙箱。my_agent 在本机 Docker + 共享卷模式下，backend 和沙箱看到的是同一份文件，因此可以把“文件读写”留在本地，只把“执行”放进沙箱；这是本平台独有条件。

### 4.6 代价与风险

- 文件读写由 backend 进程执行，隔离强度低于沙箱；必须配合 4.4 的路径限制。
- MCP 在 backend 进程运行，依赖管理员预设可信。
- 第一次 `Bash` 仍要等沙箱启动（几秒）；可在前端提示“正在启动执行环境”，或对重度用户做可选预热。
- Windows 本地开发与 Linux 沙箱路径/OS 不一致；该方案以 Linux 部署为目标。

---

## 5. 为什么不选其他方案

| 方案 | 结果 | 评价 |
| --- | --- | --- |
| 保持现状 + 给空间会话也预热 | 首条消息通常不用等 | 实现最简单，但仍然是提前建沙箱；立即输入时仍要等，不符合“按需” |
| 首轮先不带工具回答，后续再加载 | 立刻回复 | 第一条“帮我查地图”就不可用，体验不可预测 |
| 按需把 MCP/技能搬进沙箱 | 沙箱启动后切换工具 | 工具 schema 会变、MCP 状态丢失、需要跨轮重建，复杂度高 |
| **本地工作区 + exec-only 沙箱（推荐）** | 聊天秒回，执行时才建沙箱 | 工具能力完整、零拷贝、改动集中、生命周期可复用 |

---

## 6. 落地建议

建议分两步，先做成可开关的，不动默认行为：

1. **Phase 1（已完成）**：`SANDBOX_RUNTIME_MODE=full|hybrid`（默认 `full`）。`hybrid` 为宿主 Agent + 按需沙箱工具，MCP/技能本地、文件/Shell 工具在第一次调用时创建沙箱；复用现有 assignment / 租约 / 准入 / reaper / metrics。测试覆盖：首轮不建沙箱、首次工具调用才建沙箱、本地 MCP/技能、路径同构、pause/purge。
2. **Phase 2（可选）**：在 `hybrid` 基础上提供 `on_demand` 变体：Read/Write/Edit/Glob/Grep 也走本地后端，只有 Bash/代码执行创建沙箱。此时需要 `ConfinedLocalBackend` 的越权路径拒绝测试，并给“首次启动执行环境”加前端提示和指标。

当前推荐：本地 pvc 部署可切到 `hybrid` 验证体验；远程 / 不可信 MCP 场景保留 `full`。

---

## 7. 附录：代码索引

### my_agent

| 主题 | 文件 |
| --- | --- |
| 会话创建与 `workspace_id` | `backend/src/agent_platform/api/user_agents.py` |
| 工作区路径规则 | `backend/src/agent_platform/workspace/manager.py` |
| 沙箱工作区 / 懒加载 backend | `backend/src/agent_platform/workspace/sandbox/workspace.py` |
| `hybrid` 模式工作区与工具/沙箱桥接 | `backend/src/agent_platform/workspace/sandbox/hybrid.py` |
| 首次预设准备 | `backend/src/agent_platform/workspace/preparation.py` |
| 装配与生命周期 | `backend/src/agent_platform/app/runtime.py` |
| assignment / 准入 / 租约 / reaper | `backend/src/agent_platform/workspace/sandbox/` |
| 每轮工具装配（上游） | `backend/.venv/Lib/site-packages/agentscope/app/_service/_toolkit.py` |
| 每轮 get_workspace（上游） | `backend/.venv/Lib/site-packages/agentscope/app/_service/_chat.py` |

### WeKnora

| 主题 | 文件 |
| --- | --- |
| Agent 主循环 | `internal/agent/engine.go`、`internal/agent/act.go` |
| 工具注册与能力开关 | `internal/agent/tools/definitions.go` |
| 沙箱文件 / shell 工具 | `internal/agent/tools/read_file.go`、`sandbox_ls.go`、`sandbox_write.go`、`sandbox_edit.go` |
| 会话绑定与执行 | `internal/sandbox/session_manager.go`（`Execute`、`resolveSession`） |
| 生命周期协调 | `internal/sandbox/session_lifecycle.go` |
| Redis 绑定 | `internal/sandbox/session_binding.go`、`session_binding_redis.go` |
| 分配 / GC / retention | `internal/sandbox/allocation/`、`internal/application/service/sandboxalloc/` |
| 空闲清扫 / 保活 / 孤儿清理 | `internal/sandbox/docker_idle_sweeper.go`、`keepalive.go`、`orphan_reaper.go` |
| 用户共享机器 | `internal/sandbox/session_binding.go`（`UserSandboxBindingVersion`） |
| 桌面本地沙箱 | `internal/localsandbox/`（Seatbelt / Windows job） |
| MCP | `internal/mcp/client.go`、`internal/mcp/manager.go` |
| 技能 | `internal/agent/skills/manager.go` |
