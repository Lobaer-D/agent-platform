# OpenSandbox Phase 2 / Phase 3 方案

> 状态：方案（未实施）
> 日期：2026-12-07
> 前置：Phase 1 已实施并验收（本地 pvc 模式）
> 关联：[Phase 1 设计](../superpowers/specs/2026-12-07-opensandbox-phase1-design.md)、[使用教程](opensandbox-sandbox-usage.md)

## 0. 已确认的产品决策

| 决策 | 结论 |
| --- | --- |
| 自选粒度 | **用户默认 + 智能体覆盖** |
| 自制镜像 | **管理员预注册允许列表**，用户只能从列表选择 |
| 远程沙箱存储 | **远程独立 PVC**（本地/远程数据不自动迁移） |

## 1. 目标

Phase 2 让不同用户/智能体按需选择执行环境：

- `local`：backend 进程内执行（现状，默认）；
- `local-sandbox`：本机 OpenSandbox（Phase 1 已具备）；
- `remote-sandbox`：远程 OpenSandbox server（预置一台远程主机用于联调）；
- 每种环境可选管理员允许的沙箱镜像（含自制镜像）。

Phase 3 做生产化：预构建镜像、配额/监控、临时会话清理、水平扩展。

## 2. 现状与差距

Phase 1 的局限：

- 全局单一配置，切换后端需要改 `.env` 并重启；
- 只能连接本机 server；
- 镜像只能全局指定，没有允许列表；
- 远程存储与本地存储不互通；
- 首次 bootstrap 在全局锁内，会阻塞其他会话。

## 3. 数据模型

### 3.1 表结构

新增 `sandbox_profiles`（管理员维护）：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | UUID | 主键 |
| `name` | str | 展示名，唯一 |
| `backend` | enum | `opensandbox_local` / `opensandbox_remote` |
| `domain` | str | server 地址 |
| `protocol` | enum | `http` / `https` |
| `api_key_env` | str | 指向环境变量名，不存明文 |
| `image` | str | 沙箱镜像 |
| `mount_mode` | enum | `pvc` / `host` |
| `volume_name` | str | DNS-1123 卷名 |
| `workspaces_subpath` | str | 默认 `workspaces` |
| `host_workspace_root` | str | host 模式必填 |
| `enabled` | bool | 是否允许用户选择 |

用户与智能体：

- `users.default_sandbox_profile_id`：用户默认后端；
- `agents.sandbox_profile_id`：智能体覆盖（空则用用户默认）。

`sandbox_profiles.image` 必须同时存在于 `sandbox_images` 允许列表（或由后者生成），防止用户直接填任意镜像。

### 3.2 镜像允许列表

`sandbox_images`：

| 字段 | 说明 |
| --- | --- |
| `image` | 镜像名（如 `agent-platform-sandbox:latest`） |
| `description` | 用途说明 |
| `enabled` | 是否可选 |
| `built_for` | `local` / `remote` / 两者 |

管理员通过管理端 API/页面登记。用户选择「自制镜像」时只展示 `enabled=true` 且与当前 profile 兼容的镜像。

## 4. 后端改造

### 4.1 Manager 注册表

当前 `build_workspace_manager(settings)` 返回单例，无法按请求切换。改为：

```python
class WorkspaceManagerRegistry:
    def get(self, profile: SandboxProfile) -> WorkspaceManager: ...
    async def close_all(self) -> None: ...
```

- 以 `(backend, domain, protocol, api_key_env, image, mount_mode, volume_name,
  workspaces_subpath, host_root)` 为缓存键；
- 不同 profile 复用同一个 manager 实例；
- 应用关闭时统一 `close_all()`。

### 4.2 解析顺序

```text
agent.sandbox_profile_id
  → user.default_sandbox_profile_id
    → SANDBOX_BACKEND 环境默认（local）
```

- 解析结果随请求传入 `get_workspace`，不在全局单例上切来切去；
- 智能体未配置时保持 Phase 1 行为。

### 4.3 远程 server 适配

复用 `PlatformOpenSandboxWorkspaceManager`，仅连接参数不同：

- `domain`：`<sandbox-server-host>:8090`
- `protocol`：`https`（推荐）或 `http`（内网过渡）
- `api_key`：从 `api_key_env` 读取
- `volume_name`：远程 server 上的卷名（需预先创建或允许自动创建）

### 4.4 数据局部性

远程独立 PVC 意味着：

- 本地与远程工作区是两份数据；
- 切换后端不会迁移文件；
- 文件抽屉始终通过当前沙箱后端访问，路径仍为 `/workspace`；
- 空间删除时 `purge` 远程沙箱；远程卷目录的回收由 Phase 3 的 GC 任务处理；
- UI 在切换后端时提示「数据不会自动迁移」。

## 5. API 与前端

### 5.1 API

```text
GET    /api/sandbox/profiles                 # 当前用户可见的 profile
GET    /api/sandbox/images                   # 允许列表
PUT    /api/users/me/sandbox                 # 用户默认 profile
PUT    /api/agents/{agent_id}/sandbox        # 智能体覆盖
POST   /api/admin/sandbox/profiles           # 管理员维护
POST   /api/admin/sandbox/images             # 管理员登记镜像
```

### 5.2 前端

- 用户设置页：默认沙箱环境（本地 / 本机沙箱 / 远程沙箱）；
- 智能体编辑页：覆盖后端 + 镜像下拉；
- 只展示 `enabled` 的 profile/镜像；
- 远程/本地切换时显示数据不迁移提示。

## 6. 远程 server（`<sandbox-server-host>`）

> 联调凭据不写入仓库：使用 SSH key 或一次性环境变量；服务器密码仅在本地密钥管理中保存。

### 6.1 部署

- Docker + compose（与 Phase 1 相同镜像版本）；
- `config.toml`：
  - `[server]` 启用 TLS 与 `api_key`；
  - `[proxy] resolve_internal = false`；
  - `[docker] host_ip = <服务器内网 IP 或 host.docker.internal>`；
- 端口仅对平台 backend 所在网段开放，禁止公网暴露；
- 数据卷：远程 `agent-platform-backend-data`（pvc）。

### 6.2 网络

- backend 容器 → `<sandbox-server-host>:8090`（TLS）；
- 防火墙只放行 backend 出口 IP；
- 若跨网段，走内网专线/VPN，不暴露 Docker socket。

### 6.3 存储

- 远程独立 PVC，不做本地/远程共享；
- 远程卷的备份、配额、清理见 Phase 3。

### 6.4 联调步骤

1. 在服务器启动 OpenSandbox server，验证 `/health`；
2. 平台登记 remote profile 与允许镜像；
3. 选一个测试智能体切到 remote；
4. 新建会话，确认文件写入远程卷、文件抽屉可读；
5. 删除空间，确认远程沙箱被 kill；
6. 压测并发创建，观察 `[docker] port_range` 与锁竞争。

## 7. 安全

- `api_key` 只存环境变量名，不落库、不进日志；
- 远程必须 TLS；本地允许 `http` + `INSECURE_SERVER`；
- 自定义镜像只允许管理员登记，禁止用户任意镜像名；
- Docker socket 等同 root，server 只部署在受控主机；
- 审计：记录 profile 切换、镜像选择、远程连接目标；
- 不在文档/仓库中出现服务器密码。

## 8. 测试与验收

### 单元

- profile 解析优先级（agent → user → env）；
- 允许列表校验（未登记镜像拒绝）；
- manager 注册表缓存与关闭；
- 远程连接参数构造。

### 集成（本地）

- 本地沙箱 profile 与 Phase 1 一致；
- 同一用户不同智能体使用不同镜像时互不干扰。

### 集成（远程 <sandbox-server-host>）

- 连接/鉴权/TLS；
- 写入后文件抽屉可见；
- 删除空间 purge 生效；
- 并发创建不串卷；
- 后端重启后按 metadata 重新接续沙箱。

### 验收

- 用户无需改 `.env` 即可在 UI 选择本地/远程/镜像；
- 智能体覆盖优先于用户默认；
- 默认（未配置）仍是 `local`，现有部署零改动；
- 远程数据与本地数据隔离且 UI 有明确提示。

## 9. Phase 3：生产化

1. **预构建/预热镜像**：gateway 依赖预装，bootstrap 从分钟级降到秒级（已实施：`docker/sandbox.Dockerfile` 预烘焙 `/root/.agentscope`，新沙箱约 10 秒）；新建会话已改为懒加载，下一步是异步 provisioning / 预热池。
2. **全局锁优化**：创建沙箱放在共享锁之外，避免阻塞其他用户。
3. **bypass 服务端 gate**：只有沙箱模式允许「跳过权限检查」。
4. **临时会话清理**：包装 `DELETE /sessions/{id}`，purge 暂停的沙箱。
5. **远程卷 GC**：按空间/用户清理孤儿 subPath。
6. **配额与监控**：并发沙箱数、CPU/内存/磁盘、启动耗时、失败率。
7. **多副本与跨节点**：manager 缓存外置（Redis）、跨节点锁、统一镜像仓库。
8. **NFS/共享存储**（可选）：实现本地/远程数据一致，替代独立 PVC。
9. **审计与合规**：镜像来源、远程目标、命令执行留痕。

## 10. 里程碑

| 阶段 | 内容 | 预估 |
| --- | --- | --- |
| 2.1 | 数据模型 + 注册表 + 配置解析 + API | 3–5 天 |
| 2.2 | 前端选择页 + 允许列表 | 2–3 天 |
| 2.3 | 远程 server 部署与联调（<sandbox-server-host>） | 2–4 天 |
| 2.4 | 测试与文档 | 2 天 |
| 3.x | 生产化项按优先级分批 | 按需 |

## 11. 风险

| 风险 | 处理 |
| --- | --- |
| 远程网络/防火墙不通 | 先在远程主机上做连通性与 TLS 验证 |
| 远程卷与本地数据不一致 | UI 明确提示；Phase 3 提供 NFS 选项 |
| 用户选到不兼容镜像 | 允许列表按 `built_for` 过滤 + 启动自检 |
| 多 profile 缓存导致内存增长 | 注册表设上限 + TTL 清理 |
| 远程 server 版本漂移 | 固定 server/execd 版本并纳入升级流程 |
