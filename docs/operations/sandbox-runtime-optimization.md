# 沙箱运行时对比与优化参考

> 范围：`my_agent` 当前实现（AgentScope 2.x + OpenSandbox）、Tencent/WeKnora、agentscope-ai/QwenPaw。
>
> 运行时对象与“本地工作区 + exec-only 沙箱”的详细设计见 [workspace-sandbox-runtime-design.md](workspace-sandbox-runtime-design.md)。
>
> 结论先行：**现有方向是对的**——按会话绑定工作区、首次访问才创建沙箱、空闲后暂停而不是销毁。真正缺的是 WeKnora 已经补齐的那套“生命周期闭环”：**明确的沙箱寿命与保活、会话级回收、孤儿清扫、多副本协调**。QwenPaw 的“每次工具调用一个沙箱”属于另一层问题（单机工具级隔离），不应替换现有会话级沙箱，只适合借鉴其策略与超时模型。

---

## 1. 当前实现（my_agent）

### 1.1 一句话生命周期

```text
创建会话（0 成本，不建工作区）
  → 首次访问工作区（聊天/文件/技能）
  → 建目录 + 按需建 OpenSandbox 沙箱（挂载用户卷）
  → 进程内缓存，命中即复用
  → 空闲 TTL 到期：pause（保留文件系统）
  → 再次访问：按 metadata 找回并 resume
  → 删除空间：close + purge（kill）
  → 进程退出：close_all（pause）
```

### 1.2 启动与分配

| 项 | 当前行为 | 代码位置 |
| --- | --- | --- |
| 创建时机 | 惰性。创建会话只写 session 记录，返回 `session_id`；首次调用 `get_workspace` 才建目录/沙箱 | `api/user_agents.py` |
| 隔离粒度 | `IsolationPolicy.PER_SESSION` | `workspace/factory.py` |
| 工作区标识 | 空间会话：`workspace_id = space_id`；临时会话：`workspace_id = tmp_<session_id>` | `api/user_agents.py` |
| 路径映射 | 空间：`<user>/<space>`；临时：`<user>/_default/<session>` | `workspace/manager.py` |
| 挂载 | 命名卷 `workspaces/<user>` 挂到沙箱 `/workspace`；缓存卷 `users/<user>` 挂到 `/root/.cache` | `workspace/sandbox/workspace.py` |
| 沙箱查找/恢复 | 按元数据 `agentscope.workspace.id` 查 RUNNING/PAUSED，paused 则 resume | 上游 `_opensandbox_workspace.py` |
| 首次准备 | `WorkspacePreparer.ensure` 幂等安装管理员预设（MCP、技能） | `workspace/sandbox/workspace.py`、`workspace/preparation.py` |

### 1.3 运行期参数

| 配置 | 默认值 | 实际语义 |
| --- | --- | --- |
| `SANDBOX_TIMEOUT_SECONDS` | 1800 | 同时被当作：创建参数 `timeout`（**沙箱最大寿命**）、`ready_timeout`、resume/connect 超时 |
| `SANDBOX_TTL` | 3600 | 进程内缓存的空闲淘汰时间；淘汰时 `pause()`，不是 kill |
| `SANDBOX_REQUEST_TIMEOUT_SECONDS` | 600 | SDK HTTP 请求超时 |
| 空闲扫描 | 300s 一次 | 上游 manager 的 `_sweep_loop`，仅在本进程内有效 |

上游 manager 的关键行为（`agentscope/app/workspace_manager/_opensandbox_workspace_manager.py`）：

- `get_workspace` 命中缓存只刷新时间戳，**不检查沙箱是否还活着**（`:246-269`）。
- `close` = `pause()`（`:271-278`）；`close_all` 并发 pause（`:296-311`）。
- TTL 扫描器只在 manager 作为 async context 进入时启动；`create_app` 的 lifespan 确实会进入它（`_lifespan.py:63`），退出时 `close_all`。

### 1.4 销毁与回收

| 场景 | 当前行为 | 问题 |
| --- | --- | --- |
| 删除空间 | `close` + `purge`（按 metadata kill 所有沙箱）+ 删目录 | 正常 |
| 删除会话 | 上游 `SessionService.delete_session` 先 `get_workspace(...)` 再 `workspace.purge_session(...)` | **可能为了删文件而新建一个沙箱**；只删 `sessions/<sid>`，临时会话的 `_default/<sid>` 目录不删；沙箱本身不销毁 |
| 临时会话 | 无空间记录、无清理任务 | 目录与 `tmp_*` 沙箱长期残留 |
| 进程退出 | `close_all` pause | 只 pause，沙箱仍占资源；OpenSandbox 服务端最终按寿命回收 |
| 孤儿沙箱 | 无扫描任务 | OpenSandbox 服务端重启、进程崩溃、旧镜像沙箱都无人对账 |

### 1.5 当前最关键的 5 个问题

1. **寿命语义错配**：`timeout_seconds=1800` 是 SDK 的“沙箱最大寿命”（`opensandbox/sandbox.py:541` 明确写着 *Maximum sandbox lifetime*），而缓存 TTL 是 3600。沙箱可能在第 30 分钟被服务端回收，manager 却还把它当有效缓存，直到第 60 分钟才淘汰。
2. **长任务可能被中途 pause**：扫描器只看最后一次 `get_workspace` 时间。一次超过 1 小时的长对话/长任务，期间没有新的 `get_workspace` 调用，沙箱会被判定空闲并 pause，正在执行的命令直接失败。
3. **缓存不验活**：OpenSandbox 服务端重启或容器被外部杀掉后，缓存里仍是旧句柄，下一轮命令才报错，不能透明恢复。
4. **删除会话会“复活”沙箱**：删除一个已经空闲的临时会话，上游会先 `get_workspace`，于是重新创建/恢复一个沙箱，只为删几个文件。
5. **临时工作区没有 GC**：`_default/<session>` 目录和 `tmp_*` 沙箱在会话删除后仍然存在，长期累积。

---

## 2. WeKnora 的沙箱运行时

WeKnora 是 Go 后端，沙箱后端支持 Docker / CubeSandbox / E2B。三种后端在“放置、绑定、销毁”上是同一套应用层逻辑，差异只在 provider 适配器。

### 2.1 启动时机

- **首次执行沙箱操作时才创建**：`SessionManager.Execute` → `resolveScope` → `resolveSandboxForExecution`，没有绑定就 `createAndBind`。
- 打开沙箱面板、查看终端不会创建或唤醒沙箱（`website-docs/03-features/22-skills-sandbox.md:168`）。
- Docker 是“一会话一长驻容器”；Cube/E2B 是“一会话一远端沙箱”。

### 2.2 分配模型

| 机制 | 作用 |
| --- | --- |
| `session_sandbox_assignments` | 持久化“会话 → 配置 + machine digest”的放置结果；首次执行写入，释放时写 `released_at`，删除共享机器目录时写 `cleanup_due_at` |
| `SandboxUserMachine` | 按用户共享机器的逻辑登记表，记录 `machine_digest` 与 `empty_since`（空置计时） |
| `machine_digest` | `SHA-256(namespace + owner tenant/id + config tenant/id)`，决定“这是会话独占机器还是用户共享机器” |
| `sandboxalloc.Place` / `Lookup` / `Retire` | 首次放置、读取绑定、释放 |
| `session_sandbox_pin.go` | 执行期解析放置并加并发 CAS，避免同一会话并发创建两个沙箱 |
| Redis binding | 多副本共享 `session → sandbox` 绑定；provider metadata 可在 Redis 丢失后恢复 |

两种模式：

- **per-session（默认）**：每个会话独占一个沙箱，跨会话有容器/远端级隔离。
- **per-user shared**：同一用户的多个会话复用一台机器，按会话分目录；代价是机器内没有操作系统级隔离（WeKnora 文档明确警告）。

### 2.3 运行期

| 能力 | WeKnora 做法 |
| --- | --- |
| Docker 空闲回收 | 默认 `DockerIdleTTL=1800s`，由 Create/Connect 触发的后台 sweeper 执行，**没有硬寿命上限** |
| Cube/E2B | 创建时设置 TTL，`onTimeout=pause`、`autoResume=true`；恢复时自动续期 |
| keepalive | 每 `TTL/3` 刷新一次，防止长任务执行期间被回收；Docker 通过执行 `true` 触碰活动标记 |
| 终端活动 | 终端打开期间持续刷新空闲标记；关闭后按 TTL 回收 |
| 命令超时 | 默认 120s，最大 600s；后台命令单独管理 |

### 2.4 销毁与回收

| 场景 | 行为 |
| --- | --- |
| 删除会话 | `DestroySession` + 清 pin；共享机器只清会话目录，不销毁整机 |
| 删除沙箱配置 | 删除该配置下 running + paused 的沙箱 |
| 共享机器空置 | 小时级 GC，默认保留 7 天（可配 1–90 天）后销毁 |
| 孤儿沙箱 | 代码里有 `ReapOrphanSandboxes`，但**没有生产调用方**；运维仍需单独监控 |
| Docker 容器 | 没有硬寿命，活动标记可持续刷新；需要监控长期存活容器 |

### 2.5 值得借鉴的核心

1. **放置结果持久化**，不是只存在进程内存里。
2. **空闲 pause + 保活续期**，而不是“到点直接杀”。
3. **删除有明确语义**：会话删除、配置删除、共享机器空置删除是三条不同的回收路径。
4. **多副本共享绑定**（Redis），并允许从 provider metadata 恢复。
5. **没有硬寿命的 Docker 需要额外监控**——这一点 WeKnora 自己也没完全闭环，不必照抄。

---

## 3. QwenPaw 的沙箱运行时

QwenPaw 是本地 Agent OS，沙箱是**工具调用级**的 OS 隔离，不是容器池。

- 生命周期：每次工具调用创建、用完销毁（`src/qwenpaw/sandbox/__init__.py:1-27`）。
- 隔离模式：Seatbelt / Bubblewrap / Landlock / AppContainer / Write-Restricted / None。
- 治理层：`compile_sandbox_config` 根据策略生成 `SandboxConfig`（工作区读写挂载、拒绝路径、网络、超时），工具调用前决定 sandbox / allow / deny / ask。
- 超时：`SandboxConfig.timeout_seconds` 默认 30s；shell 工具 60s；REPL 300s；bootstrap 额外 180s。
- 失败策略：需要沙箱但不可用时 fail-closed；OFF 模式的 Bash 是显式 fail-open，REPL 必须沙箱。
- 工作区：按 agent 惰性创建、长期存在；沙箱本身不保存跨调用状态。

**和 my_agent 的关系**：QwenPaw 解决的是“这条 shell 命令在哪个 OS 边界里跑”，my_agent 解决的是“这个会话的文件、依赖、进程状态放在哪台沙箱里”。两者是不同层，不应互相替代。

可以借鉴的部分：

- 工具级超时 + 失败关闭（尤其 shell/MCP 网关调用）。
- 按策略编译沙箱配置，而不是全局开关。
- 明确区分“需要沙箱”和“可以无沙箱”的工具。

不建议借鉴的部分：

- 每次工具调用创建沙箱：会放大会话内命令的冷启动成本，也无法保留 `pip install`、后台进程、长任务等会话状态。

---

## 4. 三者对比

| 维度 | my_agent（当前） | WeKnora | QwenPaw |
| --- | --- | --- | --- |
| 隔离单位 | 会话工作区 / 沙箱 | 会话或用户共享机器 | 单次工具调用 |
| 创建时机 | 首次访问工作区 | 首次沙箱操作 | 每次工具调用 |
| 分配方式 | `workspace_id` 元数据 + 持久 assignment 表 + 进程内缓存 | 持久 assignment + machine digest + Redis | 无分配，按调用创建 |
| 跨调用状态 | 保留（卷 + pause/resume） | 保留（容器/远端文件系统） | 不保留（工作区保留） |
| 空闲策略 | 进程内 TTL → pause | TTL/空闲 → pause + keepalive | 调用结束立即销毁 |
| 删除语义 | 空间删除 purge；会话删除不彻底 | 会话/配置/共享机器三条路径 | 调用结束即销毁 |
| 孤儿回收 | 无 | 有 GC，孤儿 reaper 未接线 | 不需要（无长驻实例） |
| 多副本 | Redis 创建租约（`SET NX PX` + 续租），绑定仍以 DB assignment 为准 | Redis 绑定 + CAS | 单机 |
| 冷启动成本 | 首次约 19s，复用约 1s | 首次数秒到数十秒，复用/恢复更快 | 每次几十到几百 ms（OS 级） |
| 适用场景 | 平台型、有状态会话 | 平台型、多后端、多租户 | 本地单机、工具级安全 |

---

## 5. 优化参考（以 WeKnora 为主）

### 5.0 目标状态

```text
会话创建 ──▶ 无沙箱
首次访问 ──▶ 查持久 assignment ──▶ 有：resume/attach
                                  └─▶ 无：create + 写 assignment
运行中   ──▶ 每次访问 touch + 长任务心跳续期
空闲     ──▶ pause（保留卷），TTL 可配置
删除会话 ──▶ 只清会话目录 + 关闭缓存句柄，不唤醒沙箱
定时任务 ──▶ 对账：DB 会话 ↔ 沙箱 ↔ 目录；清理孤儿
多副本   ──▶ Redis 租约/绑定，避免互相 pause
```

WeKnora 概念到当前代码的映射：

| WeKnora | my_agent 对应落点 |
| --- | --- |
| `session_sandbox_assignments` | 新增 `sandbox_assignments` 表（P1-1）；当前只有 session 里的 `workspace_id` |
| `sandboxalloc.Place / Lookup / Retire` | `PlatformOpenSandboxWorkspaceManager.get_workspace / close / purge` |
| `session_sandbox_pin.go` 的 CAS | manager 的缓存锁 + 同一 workspace 的单飞重建（P0-5） |
| `docker_idle_sweeper.go` | 上游 `_sweep_loop`（已存在，需补保活） |
| `keepalive.go` | 新增 `touch()` + 长任务心跳（P0-2） |
| `DestroySession` | 平台层会话删除清理（P0-3） |
| `gc.go` / `retention.go` | `sandbox_reaper` 定时对账（P0-4 / P2） |
| Redis binding | 已复用 `Settings.redis_url` 实现 `SandboxLease`（创建租约，P2） |

### P0：先修正确性与稳定性

#### P0-1 拆分“寿命 / 就绪超时 / 空闲 TTL”

**现状**：`sandbox_timeout_seconds=1800` 同时传给 `Sandbox.create(timeout=...)`（最大寿命）和 `ready_timeout`，还被上游用于 `resume_timeout` / `connect_timeout`。`sandbox_ttl=3600` 大于寿命，缓存会指向已过期沙箱。

**改法**：

- 在 `MountedOpenSandboxWorkspace._create_sandbox()`（`sandbox_workspace.py:143-166`）中：
  - `timeout` 使用新的 `lifetime_seconds`（建议默认 24h，或至少大于 TTL 的 2 倍）。
  - `ready_timeout` 使用独立的 `ready_timeout_seconds`（建议 60s）。
- 覆写 `_attach_existing_sandbox()`，`resume_timeout` / `connect_timeout` 也使用 `ready_timeout_seconds`。
- 在 `Settings` 中新增 `sandbox_lifetime_seconds`、`sandbox_ready_timeout_seconds`，保留旧变量做兼容映射。
- 缓存命中时按需 `sandbox.renew(lifetime)`（OpenSandbox SDK 提供了 `renew()`，当前代码从未调用）。

**验收**：

- 空闲 31–60 分钟后再次访问，不出现 “sandbox not found”，命中率 > 99.9%。
- 创建/恢复失败时日志能区分“就绪超时”和“寿命到期”。

#### P0-2 长任务保活，禁止运行中 pause

**现状**：sweeper 只看 `get_workspace` 的时间戳。一次 2 小时的长任务在第 1 小时会被 pause。

**改法**：

- 给 `MountedOpenSandboxWorkspace` 增加 `touch()`，由 manager 暴露 `touch(workspace_id)` 刷新缓存时间戳。
- 在聊天运行期间启动轻量心跳（例如每 `min(ttl/3, 5min)` 调一次），运行结束取消；可挂在现有 ChatService 的 run registry 或中间件上。
- 或者更简单：sweeper 跳过“有活跃 run”的 workspace（需要平台侧维护 active set）。
- 对齐 WeKnora 的 `TTL/3` 保活节奏。

**验收**：

- 构造 2 小时流式任务，在第 90/120 分钟执行 shell，全部成功。
- 空闲任务仍能在 TTL 后正常 pause，资源不泄漏。

#### P0-3 删除会话不得创建/唤醒沙箱

**现状**：上游 `SessionService.delete_session` 在删除记录后调用 `get_workspace(...)`，再 `purge_session`（`_service/_session.py:404-424`）。如果沙箱已被回收，这一步会新建一个沙箱只为删文件；临时会话目录也不会被删。

**改法**（任选其一，推荐 A）：

- **A. 平台层接管会话删除**：新增 `PlatformSessionService` 或平台路由，先 `workspace_manager.close_if_cached(workspace_id)`（不创建），再按 `workspace_dir(user, workspace_id)` 直接删目录（pvc 模式下 backend 与沙箱同卷，能直接删），最后调用 `storage.delete_session`。对共享空间只删 `sessions/<sid>`，对临时会话删整个 `_default/<sid>`。
- **B. 给 manager 增加 `get_workspace(..., allow_create=False)`**，删除路径传 `False`；拿不到缓存就直接做文件清理。
- 无论哪种，都要保证删除请求 **0 次沙箱创建**。

**验收**：

- 删除一个已空闲 1 小时的临时会话：沙箱创建数 0，目录在请求内消失。
- 删除正在运行的会话：先取消 run，再清理，不出现半删状态。

#### P0-4 临时工作区与孤儿沙箱回收

**现状**：`tmp_<session>` 目录、`tmp_*` 沙箱、服务重启后的旧沙箱都没有清理。

**改法**：

- 在 `runtime.py` 的 lifespan 中启动小时级 `sandbox_reaper`（可复用 `asyncio` 后台任务，退出时取消）。
- 对账三份数据：
  1. 平台 DB 的会话记录（`storage.list_sessions`，按用户/agent 遍历）；
  2. 工作区目录 `<workspace_root>/<user>/_default/*` 与空间目录；
  3. OpenSandbox 沙箱列表（按 metadata `agentscope.workspace.id` / `agentscope.user.id`）。
- 规则：
  - 目录存在但会话不存在且超过保留期（建议 7 天，参考 WeKnora 默认值）→ 删目录。
  - 沙箱存在但 workspace 不属于任何会话/空间 → `kill`。
  - 删除空间/会话后写入 `cleanup_due_at` 之类的重试标记，失败下一轮再试。
- 所有操作幂等，单条失败只记日志，不阻塞整轮。

**验收**：

- 删除会话 24 小时后，`_default` 下无残留目录、OpenSandbox 无对应沙箱。
- reaper 连续跑 10 轮不产生重复删除/报错。

#### P0-5 缓存命中先验活，失败自动重建

**现状**：缓存命中直接返回旧句柄，服务端重启/容器被杀后下一轮命令才报错。

**改法**：

- 在 `PlatformOpenSandboxWorkspaceManager.get_workspace()` 命中缓存后做一次轻量探活（`is_running()` / `get_info()`，带 1–2s 超时）。
- 探活失败：从缓存移除、`close` 旧句柄（吞异常）、按原流程重建/恢复；同一 workspace 用单飞锁避免并发重建。
- 参考 WeKnora `Resolve` 的 “recover or createAndBind” 语义。

**验收**：

- 手工 kill 沙箱后，下一轮聊天透明恢复，额外延迟 < 3s（不含 bootstrap）。
- 并发 10 个请求命中同一失效缓存，只重建 1 次。

### P1：性能、成本与可运维性

#### P1-1 持久化沙箱 assignment

新增表（或扩展现有 session 投影）：

```text
sandbox_assignments(
  workspace_id PK,
  user_id, agent_id, session_id NULL,
  sandbox_id NULL,
  image_digest,
  state,              -- creating/running/paused/deleting
  last_active_at,
  created_at,
  expires_at,
  cleanup_due_at NULL
)
```

用途：reaper 对账、跨副本查询、stale image 判断、监控面板。WeKnora 用 `session_sandbox_assignments` + `sandbox_user_machines` 做同样的事；当前 `workspace_id` 虽然已经在 session record 里，但缺 `sandbox_id`、`last_active_at`、`image_digest`。

**验收**：不扫文件系统也能列出“所有活跃/空闲/孤儿沙箱”。

#### P1-2 可选的 per-user 共享机器

- 新增 `SANDBOX_ISOLATION=per_session|per_user`，默认 `per_user`。
- 共享模式下，同一用户的临时会话复用同一 `workspace_id`（`_shared`），路径 `<user>/_shared`；会话级文件仍放 `sessions/<sid>`，但用户文件共享；显式空间保持独立。
- 复用现有 `IsolationPolicy.PER_USER` 的语义，但需要改 `workspace_parts` 的映射，不能直接用上游的 deterministic id 当目录名。
- 明确文档警告：共享机器内没有 OS 级隔离，适合“个人助理”场景，不适合强隔离租户。

**验收**：同一用户 5 个会话只跑 1 个沙箱；关闭开关后行为完全回到 per-session。

**已实现**：`SANDBOX_ISOLATION=per_user` 仅作用于 OpenSandbox 后端的临时会话；新会话统一绑定 `_shared`（`workspace_parts` → `<user>/_shared`），显式空间仍使用空间 id。删除共享会话只清理 `_shared/sessions/<id>`，不会 kill 共享沙箱。上游 raw session 路由未显式给 `workspace_id` 时，manager 的 `assign_workspace_id` 也返回 `_shared`。

#### P1-3 预热点（谨慎）

上游已有 `WorkspacePrewarmMixin`（`_prewarm.py`），E2B/Docker manager 已接入，OpenSandbox manager **没有**接入。原因是 OpenSandbox 的卷是创建时绑定的，匿名预建沙箱无法服务任意用户。

可行路径：

- **per-user 共享模式 + 用户首次登录后异步预热**：卷已挂到用户根，预热沙箱可直接复用。
- **只预热镜像/网关**：让 OpenSandbox server 提前拉镜像、缓存 bootstrap 产物，降低首次创建时间；不预建沙箱。
- 不建议在 per-session 模式下做匿名池，收益低且会引入跨用户卷风险。

**验收**：回访用户首次访问 p95 从约 19s 降到 10s 以内；预热失败不影响正常创建。

**已实现**：默认 `SANDBOX_ISOLATION=per_user`。会话创建成功后，若后端为 OpenSandbox、隔离模式为 `per_user` 且 `SANDBOX_PREWARM_ENABLED=true`，manager 会 `asyncio.create_task` 在后台对该用户的 `_shared` 执行 `get_workspace` + `ensure_initialized()`。任务会再次确认会话仍存在，避免为已删除会话创建沙箱；失败只记日志，首轮聊天仍走惰性创建/恢复。`per_session` 模式不预热（workspace_id 在会话创建后才确定，无法安全匿名预建）。预热构建受 `SANDBOX_PREWARM_MAX_CONCURRENCY`（默认 2）限制；应用关闭时 `stop_prewarm()` 最多等待 10 秒后取消剩余任务。

#### P1-4 首次准备状态持久化

`WorkspacePreparer` 目前用进程内 `_prepared` 集合。重启或多副本会重复执行预设安装。建议在 workspace 根写 `.prepared.json`（preset 版本/摘要/时间），启动时读取；摘要不变则跳过，技能仍用现有硬链接缓存保证幂等。

**验收**：第二个副本/重启后首次访问不重复安装 MCP/技能；摘要变化时能自动重装。

**已实现**：成功应用预设后，在 `<workdir>/sessions/<session_id>/.prepared.json` 写入 `{version, digest, prepared_at}`；digest 只覆盖预设中的 MCP 与技能（模型/知识库/语音变更不触发重装）。下次进程/副本访问先比对 digest，一致则跳过 `apply_preset`。标记放在会话目录内，上游 `purge_session` 删除会话时一并清理。存在安装 warning 时不写标记，重启后会重试失败项。多副本同时首次访问由 Redis 创建租约串行化，后到的副本命中标记后跳过。

### P2：生产化

| 项 | 做法 | 参考 |
| --- | --- | --- |
| 镜像滚动 | 已实现：assignment 记录 image/digest；策略 `next_turn` / `new_session` / `manual`；变化时 `purge` 后重建 | WeKnora 技能更新策略 |
| 全量 GC | 小时级 retention GC，默认 7 天；对账 DB/目录/沙箱 | WeKnora `retention.go` / `gc.go` |
| 多副本协调 | 已实现创建租约：`SET NX PX` + 续租，包住 `initialize()`；超时/Redis 故障降级为无租约 | WeKnora Redis binding |
| 配额与准入 | 已实现：每用户/全局 running+creating 上限、创建并发信号量；超限以工具错误返回 | 上游 `PrewarmConfig.max_creating` |
| 资源与网络 | 已实现配置：`SANDBOX_RESOURCE_CPU/MEMORY`、`SANDBOX_NETWORK_DEFAULT_ACTION` + `SANDBOX_NETWORK_ALLOW`；留空沿用 provider 默认 | WeKnora Docker 默认 2C/2G/512 pids |
| 可观测性 | 已实现：`GET /api/admin/stats/sandboxes` 返回状态计数 + 进程内 init/pause/kill/prewarm/quota 计数与耗时 | 新增 metrics + 审计 |
| 远端部署 | OpenSandbox server 独立部署，TLS + API key；不要把 Docker socket 暴露到公网 | 现有运维文档已警告 |

**镜像滚动已实现**：`platform_sandbox_assignments` 记录 `image` / `image_digest`。`SANDBOX_IMAGE` 或 `SANDBOX_IMAGE_DIGEST` 与记录不一致时，按 `SANDBOX_IMAGE_ROLLOUT` 处理：

- `manual`：不自动重建，由运维删除空间/会话或手工 purge。
- `new_session`（默认）：当新会话绑定到旧沙箱时，先 `purge` 旧沙箱再重建；同一会话继续复用。
- `next_turn`：下次解析工作区时立即重建，即使进程缓存命中。

`new_session` 在 per-session 模式下通常无需触发（新会话本来就有新 `workspace_id`）；在 per-user 共享模式下，会话创建后的预热会顺带完成滚动。重建期间该 workspace 的其他会话会短暂中断，`next_turn` 请谨慎使用。

**配额与准入已实现**：`SandboxAdmission` 在 `ensure_initialized()` 内、真正调用 `initialize()` 前检查：

- `SANDBOX_MAX_RUNNING_PER_USER`（默认 0=不限）：该用户 `creating + running` 的 assignment 数。
- `SANDBOX_MAX_RUNNING_GLOBAL`（默认 0=不限）：全局同类计数。
- `SANDBOX_CREATE_MAX_CONCURRENCY`（默认 4）：同时启动容器的信号量，超出的创建排队。

进程内用 `_admitted` 预留集合覆盖“已准入但状态尚未写成 running”的窗口，避免同一进程并发请求同时抢到最后一个名额。计数读取失败时跳过配额检查，不让数据库抖动阻断创建。超限抛出 `SandboxQuotaExceeded`，在聊天中以工具错误呈现；多副本下计数为近似值，精确全局配额依赖后续 Redis 租约。

**资源与网络已实现**：

- `SANDBOX_RESOURCE_CPU` / `SANDBOX_RESOURCE_MEMORY` 组装为 OpenSandbox `resource` 字典，创建时传入；留空不限制。
- `SANDBOX_NETWORK_DEFAULT_ACTION` / `SANDBOX_NETWORK_ALLOW` 组装 `NetworkPolicy`：设置任一后默认 `deny`，allow 列表逐条生成放行规则；两者都留空则不发送策略，保持现有联网行为。
- 注意：默认改为 deny 会影响 MCP/npm/pip 下载，生产启用前应把依赖域名加入 allow 列表。

**可观测性已实现**：新增 `GET /api/admin/stats/sandboxes`（仅管理员），返回：

- `states`：`platform_sandbox_assignments` 按状态聚合，重启后仍保留。
- `active`：`creating + running`。
- `metrics`：进程内 `sandbox_metrics` 快照，包括 `initialize` 成功/失败与耗时、`pause`、`kill`/`kill.failure`、`purge.failure`、`prewarm` 成功/失败、`image.rollout`、`quota.denied`。

指标是进程内的，重启清零；多副本需要逐副本采集，后续可接 Prometheus。

**多副本创建租约已实现**：配置 `REDIS_URL` 后，`SandboxLease` 在 `ensure_initialized()` 的 `initialize()` 外层持有 `agent-platform:sandbox-lease:<workspace_id>`：

- `SET key token NX PX ttl` 抢占；`SANDBOX_LEASE_TTL_SECONDS`（默认 120）到期自动释放，后台每 TTL/3 续租。
- 未抢到时每 250ms 轮询，超过 `SANDBOX_LEASE_WAIT_SECONDS`（默认 300）记日志并降级为无租约创建。
- 释放用 Lua compare-and-delete，避免误删其他副本的租约。
- Redis 异常同样降级，不阻断聊天。精确全局配额/选主清扫仍可在此基础上继续扩展。

---

## 6. 不建议照搬的部分

- **WeKnora 的完整 allocator**：`machine_digest`、legacy sticky、Cube/E2B 适配器、按 provider 的 TTL 策略。当前只有 OpenSandbox 一种后端，先把生命周期闭环做好，比引入多后端放置框架收益更大。
- **Docker commit 技能快照**：WeKnora 用镜像快照分发技能；当前用共享缓存卷 + 硬链接已经够用，且更容易清理。
- **终端/桌面 WebSocket 中继**：属于交互层，和沙箱生命周期解耦，后续需要时再加。
- **QwenPaw 的 per-call 沙箱**：会破坏会话状态；只借鉴其工具级超时、fail-closed、策略编译。
- **WeKnora 的孤儿 reaper 现状**：它有实现但没有生产调用方，说明“写了 reaper”不等于“接好线”；我们的 P0-4 必须把定时任务真正挂到 lifespan。

---

## 7. 落地路线

### Sprint 1（P0，1–2 周）

1. 拆分 lifetime / ready timeout / idle TTL，缓存命中 `renew`。
2. 长任务心跳保活。
3. 缓存命中验活 + 单飞重建。
4. 会话删除改为“不创建沙箱”的清理路径。
5. 临时工作区 + 孤儿沙箱 reaper 接入 lifespan。

### Sprint 2（P1，2–3 周）

1. `sandbox_assignments` 表与对账查询。
2. per-user 共享模式开关（默认关闭）。
3. `WorkspacePreparer` 状态持久化。
4. 创建/恢复/暂停/销毁 metrics 与面板。

### Sprint 3（P2，按需）

1. 镜像滚动策略（已完成）。
2. 多副本 Redis 创建租约（已完成）；选主清扫待做。
3. 配额、准入、资源默认值（已完成）。
4. 远端 OpenSandbox + TLS 部署。

---

## 8. 验收指标

| 指标 | 当前基线 | 目标 |
| --- | --- | --- |
| 新建会话 | ~0.04s | 保持 |
| 首次访问（冷启动 + gateway） | ~19s | 回访用户 < 10s；新用户 < 15s |
| 同会话复用 | ~1s | 保持；恢复失败率 < 0.1% |
| 空闲 31–60 分钟后复用 | 可能失败（寿命 1800 < TTL 3600） | 成功率 > 99.9% |
| 2 小时长任务中途命令 | 可能被 pause | 0 次中途 pause |
| 删除空闲会话 | 可能新建沙箱 | 0 次沙箱创建 |
| 临时目录/沙箱残留 | 无回收 | 删除 24h 后为 0 |
| 孤儿沙箱 | 无对账 | 每轮 reaper 清零或告警 |

压测方法：

- 用 10 个用户 × 5 个会话，交替执行 shell + 文件读写，观察创建/恢复耗时与沙箱数。
- 人为 kill 沙箱、重启 OpenSandbox server、重启 backend，验证透明恢复。
- 构造 2 小时长任务与 31/61 分钟空闲场景，验证寿命与 TTL 边界。

---

## 实施进展（2026-12-08）

已完成：

- **创建时机（`full` 模式）**：`SANDBOX_LAZY_CREATE=true`。`get_workspace` 只返回冷态工作区，内置工具绑定 `LazyOpenSandboxBackend`，首次 shell/文件操作才 `ensure_initialized()`。无 MCP/技能预设的纯聊天会话不会创建沙箱；有预设的会话仍会在首轮准备时创建，因为工具清单必须来自沙箱。
- **`hybrid` 运行时（参考 WeKnora）**：新增 `SANDBOX_RUNTIME_MODE=full|hybrid`（默认 `full`）。`hybrid` 使用 `HybridOpenSandboxWorkspace(LocalWorkspace)`：MCP/技能在 backend 本地，工作区首次访问不创建沙箱；内置 Read/Write/Edit/Glob/Grep/Bash 绑定 `LazySandboxBackend`，第一次真实工具调用才创建“裸执行沙箱”（无 gateway/MCP/技能）。沙箱把用户卷挂到与 backend 相同的绝对路径，复用 assignment、租约、准入、reaper、镜像滚动与指标。要求 `pvc` 挂载，`hybrid` 下不预热。
- **寿命拆分**：`SANDBOX_LIFETIME_SECONDS`（默认 86400）传给 `Sandbox.create(timeout=...)`；`SANDBOX_TIMEOUT_SECONDS` 只用于 ready/resume/connect；缓存命中会按 `lifetime/3` 节流调用 `renew()`。
- **健康自愈**：缓存命中先探活，失败则 `close` 后重建；探活 30 秒节流。
- **删除会话**：识别“记录已删除”的 `get_workspace` 调用，直接清理临时目录（临时会话同时 kill 沙箱）或 `sessions/<id>`，不再为了删文件创建沙箱。
- **长任务保活**：`SandboxKeepaliveMiddleware` 在整轮回复期间按 `TTL/3` 刷新缓存时间戳并续期，避免运行中被 sweeper `pause`。
- **定时 reaper**：`SandboxReaper` 在 lifespan 中启动，小时级对账临时目录与 `tmp_*` 沙箱；只清理无会话且超过保留期（默认 7 天）的条目，数据库枚举不完整时整轮跳过，支持 `SANDBOX_REAPER_DRY_RUN`。
- **assignment 持久化**：新增 `platform_sandbox_assignments`（workspace_id、user/agent/session、sandbox_id、image、state、last_active_at、expires_at）。`SandboxAssignmentStore` 以 best-effort 方式在 `get_workspace` 首次命中时 `ensure`、状态迁移时 `set_state`、保活时 `touch`、`purge` 成功时删除、失败时标记 `failed`。表仅缓存运行时状态，会话记录仍是绑定关系的唯一事实来源。
- **per-user 共享模式**：新增 `SANDBOX_ISOLATION=per_session|per_user`（默认 `per_user`）。`per_user` 下 OpenSandbox 后端的临时会话统一绑定 `_shared` 工作区，同一用户的 5 个会话只跑 1 个沙箱；显式空间不受影响。会话删除只清理 `_shared/sessions/<id>`。本地后端保持原布局。
- **共享沙箱预热**：`SANDBOX_PREWARM_ENABLED=true`（默认）时，`per_user` 模式下创建会话会在后台预热该用户的 `_shared` 沙箱，缩短首轮聊天等待；`per_session` 模式不预热。预热失败只记日志，不影响正常惰性创建。
- **准备状态持久化**：`WorkspacePreparer` 在会话目录写 `.prepared.json`（MCP/技能摘要）。重启或多副本首次访问命中相同摘要时跳过 `apply_preset`；摘要变化自动重装；有安装 warning 时不写标记，重启重试。
- **镜像滚动**：assignment 记录 `image` / `image_digest`；`SANDBOX_IMAGE_ROLLOUT=manual|new_session|next_turn` 控制旧沙箱何时 `purge` 重建，默认 `new_session`。
- **配额与准入**：`SandboxAdmission` 在创建前检查每用户/全局 `creating + running` 上限，并用信号量限制并发创建；超限以工具错误返回。默认 0=不限，`SANDBOX_CREATE_MAX_CONCURRENCY=4`。
- **资源与网络**：`SANDBOX_RESOURCE_CPU/MEMORY` 映射为创建资源限制；`SANDBOX_NETWORK_DEFAULT_ACTION` + `SANDBOX_NETWORK_ALLOW` 映射为出站 `NetworkPolicy`，默认不发送策略以保持现有联网行为。
- **可观测性**：管理员接口 `GET /api/admin/stats/sandboxes` 返回 assignment 状态聚合与进程内生命周期计数/耗时。
- **多副本租约**：配置 `REDIS_URL` 后，`initialize()` 外层持有 Redis `SET NX PX` 租约并自动续租；等待超时或 Redis 故障降级为无租约创建。

仍待落地：选主清扫、基于租约的精确全局配额、Prometheus 指标导出。

## 附录：关键代码索引

| 主题 | 文件 |
| --- | --- |
| 沙箱 manager / 卷挂载 / purge | `backend/src/agent_platform/workspace/sandbox/workspace.py` |
| assignment 表与状态仓库 | `backend/src/agent_platform/db/models.py`、`workspace/sandbox/assignments.py` |
| 工作区路径映射 | `backend/src/agent_platform/workspace/manager.py` |
| 首次预设安装 | `backend/src/agent_platform/workspace/preparation.py` |
| 生命周期接线 | `backend/src/agent_platform/app/runtime.py` |
| 会话创建（惰性） | `backend/src/agent_platform/api/user_agents.py` |
| 空间删除（close + purge） | `backend/src/agent_platform/api/spaces.py`、`spaces/service.py` |
| OpenSandbox manager 上游 | `backend/.venv/Lib/site-packages/agentscope/app/workspace_manager/_opensandbox_workspace_manager.py` |
| 会话删除上游 | `backend/.venv/Lib/site-packages/agentscope/app/_service/_session.py:327-425` |
| 预热点 mixin | `backend/.venv/Lib/site-packages/agentscope/app/workspace_manager/_prewarm.py` |
| WeKnora 放置/绑定 | `.tmp/repos/WeKnora/internal/application/service/sandboxalloc/`、`session_sandbox_pin.go` |
| WeKnora 生命周期 | `.tmp/repos/WeKnora/internal/sandbox/session_lifecycle.go`、`session_manager.go` |
| WeKnora 回收 | `.tmp/repos/WeKnora/internal/sandbox/docker_idle_sweeper.go`、`keepalive.go`、`allocation/retention.go` |
| QwenPaw 沙箱 | `E:/my_project/study/QwenPaw/src/qwenpaw/sandbox/` |
| QwenPaw 治理 | `E:/my_project/study/QwenPaw/src/qwenpaw/governance/resource_governor.py` |
