# OpenSandbox 沙箱接入（Phase 1：本地可用）设计

- 日期：2026-12-07
- 状态：已确认
- 分支：`feat/opensandbox-phase1`
- 关联文档：[OpenSandbox 沙箱服务接入方案](../../operations/opensandbox-integration-plan.md)

## 1. 背景

平台当前的 `SpacedLocalWorkspaceManager` 把工作区落在
`workspace_dir/<user_id>/<space_id|_default/<session>>`，智能体工具仍直接在
backend 进程的宿主机上执行。要安全地启用 `permission_mode=bypass`（跳过权限
检查），需要把命令执行和文件操作放进隔离容器。

AgentScope 2.0.12 已内置 `OpenSandboxWorkspace` /
`OpenSandboxWorkspaceManager`，OpenSandbox 1.3.0 SDK 支持
`Sandbox.create(volumes=[...])`，但上游 Workspace 在 2.0.12 中**没有暴露
`volumes` 参数**。平台侧只需补一个很小的子类，把共享工作区卷挂进沙箱。

本设计只覆盖 Phase 1：**默认保持本地工作区，通过配置切到本地 OpenSandbox**。

## 2. 目标与非目标

### 目标

1. 新增 `SANDBOX_BACKEND=opensandbox` 配置，切换后命令与文件操作在沙箱内执行。
2. 沙箱挂载当前用户的工作区根：智能体读写的就是平台文件抽屉看到的数据。
3. 保持现有目录与隔离语义：
   - 空间会话：`workspace_id = <space_id>`；
   - 临时会话：`workspace_id = tmp_<session_id>`；
   - 用户之间不可见；文件抽屉可上溯到用户根，不能跨用户。
4. 本地 `docker compose --profile sandbox up` 可启动 OpenSandbox server。
5. 删除空间时同时 kill 沙箱，避免残留。
6. 默认 `SANDBOX_BACKEND=local`，现有部署行为不变。

### 非目标（Phase 2/3 再做）

- 预构建专用 sandbox 镜像与 bootstrap 预热；
- 远程 sandbox 服务器的 host/NFS/TLS/api_key 实机验证（代码分支保留）；
- `bypass` 仅允许在沙箱模式使用的服务端 gate；
- 临时会话删除后的沙箱 purge（上游 `DELETE /sessions/{id}` 路由）；
- 配额、监控、多 backend 副本与跨节点锁。

## 3. 总体架构

```text
backend 容器                                    OpenSandbox server（compose profile）
┌──────────────────────────┐    HTTP 8090      ┌──────────────────────────────┐
│ workspace 工厂            │ ────────────────> │  创建 sandbox 容器            │
│  ├─ local: SpacedLocal…  │                   │  挂载 pvc / host 卷           │
│  └─ opensandbox: Platform│                   └──────────────┬───────────────┘
│     OpenSandboxWorkspace │                                  │
│                          │       同一个 Docker 命名卷         │
│ /app/data/workspaces     │ <────────────────────────────────┘
└──────────────────────────┘
                sandbox 内：/workspace = workspaces/<user_id>
                             /workspace/<space_id> = 该空间工作目录
```

### 3.1 运行时序

1. `.env` 设置 `SANDBOX_BACKEND=opensandbox`、`SANDBOX_DOMAIN=opensandbox-server:8090`；
2. `docker compose --profile sandbox up -d` 启动 OpenSandbox server 与 backend；
3. backend 启动时由工厂选择 Manager，此时**不创建沙箱**；
4. 用户新建会话 / 临时会话：
   - 平台在 backend 侧 `mkdir -p` 用户目录与工作区目录，确保命名卷的 `subPath` 存在；
   - Manager 调用 `Sandbox.create(..., volumes=[pvc → /workspace])`；
   - AgentScope 在 `/workspace/<space|_default/session>` 下创建
     `skills/`、`sessions/`、`data/`，并完成首次 bootstrap（apt + uv +
     agentscope + gateway）；
5. 工具调用与文件 API 通过 `workspace.get_backend()` 在沙箱内执行；
6. 删除空间：`close()` → `purge()` kill 沙箱 → 删除共享存储目录。

### 3.2 挂载映射

| 会话类型 | `workspace_id` | 卷 subPath | 沙箱内 `workdir` |
| --- | --- | --- | --- |
| 空间会话 | `<space_id>` | `workspaces/<user_id>` | `/workspace/<space_id>` |
| 临时会话 | `tmp_<session_id>` | `workspaces/<user_id>` | `/workspace/_default/<session_id>` |

卷统一挂在 `/workspace`。AgentScope 的内部目录（`skills`、`sessions`、
`data`、`.mcp`）落在具体工作区目录内，与本地模式一致；用户根下只会有
各空间目录和 `_default`。

## 4. 详细设计

### 4.1 统一 Manager 接口

新增 `backend/src/agent_platform/sandbox_workspace.py`，并在
`backend/src/agent_platform/runtime.py` 用工厂选择：

```python
def build_workspace_manager(settings):
    if settings.sandbox_backend == "opensandbox":
        return PlatformOpenSandboxWorkspaceManager(...)
    return SpacedLocalWorkspaceManager(
        basedir=settings.workspace_dir,
        isolation=IsolationPolicy.PER_SESSION,
    )
```

两个 Manager 统一暴露以下方法，路由与中间件不再直接做路径判断：

| 方法 | local | opensandbox |
| --- | --- | --- |
| `get_workspace(...)` | 现有逻辑 | mkdir 用户/工作区目录，再创建或复用沙箱 |
| `file_root(user_id)` | `<workspace_dir>/<user_id>` | `/workspace` |
| `file_workspace_root(user_id, workspace_id)` | `<workspace_dir>/<user_id>/<space>` | `/workspace/<space>`（临时会话为 `/workspace/_default/<session>`） |
| `is_file_path_allowed(user_id, workspace_id, path)` | realpath + commonpath | posixpath.normpath 后必须以 `/workspace` 为根 |
| `purge(workspace_id)` | no-op | 按 metadata 找 sandbox 并 kill |

空间/临时会话到相对路径的映射抽成公共函数（从
`SpacedLocalWorkspaceManager._workspace_parts()` 与
`_validate_workspace_path()` 提取），local 与 sandbox 两个 Manager 共用，
避免两套校验规则漂移。

### 4.2 MountedOpenSandboxWorkspace

`MountedOpenSandboxWorkspace(OpenSandboxWorkspace)`：

- `super().__init__()` 之后设置 `self.workdir = f"/workspace/{subpath}"`；
- 重写 `_create_sandbox()`：复用上游约 20 行构造逻辑，加入
  `volumes=self._volumes()`；
- `_volumes()` 是纯函数，便于单元测试：

```python
Volume(
    name=f"ws-{user_id}-{workspace_id}",
    pvc=PVC(claim_name=volume_name)      # pvc 模式
    # host=Host(path=f"{host_workspace_root}/{user_id}")  # host 模式
    sub_path=f"{volume_workspaces_subpath}/{user_id}",
    mount_path="/workspace",
    read_only=False,
)
```

- host 模式分支一并实现，Phase 1 只验证 pvc；
- 固定 AgentScope 版本，并用单元测试捕获 `Sandbox.create` 的关键字参数，
  防止上游签名变化后静默失效。

### 4.3 PlatformOpenSandboxWorkspaceManager

`PlatformOpenSandboxWorkspaceManager(OpenSandboxWorkspaceManager)`：

- `_build_and_start()` 构造 `MountedOpenSandboxWorkspace`，传入
  `workspace_subpath` 与卷配置；
- `get_workspace()` 在调用 `super()` 前确保
  `os.path.join(workspace_root, *parts)` 存在。原因：Docker 命名卷的
  `subPath` 必须已存在，否则挂载失败；
- `purge(workspace_id)`：先从缓存移除并 `close()`（pause），再用
  `SandboxManager.list_sandbox_infos` 按 `agentscope.workspace.id` 过滤，
  对结果调用 `kill_sandbox()`；错误记录日志后继续，避免阻塞删除流程；
- 不复制上游缓存/重建/清扫逻辑，只覆盖上述钩子。

### 4.4 路径守卫

`backend/src/agent_platform/middleware.py` 的
`_workspace_path_allowed` 保留 query 解析和 session 记录查询，把最后的
包含性判断交给 `manager.is_file_path_allowed(...)`：

- local：沿用现有 `os.path.realpath` + `commonpath`；
- sandbox：`posixpath.normpath` 后要求等于 `/workspace` 或以 `/workspace/`
  开头；拒绝 `..`、NUL、`/workspace-evil`；
- 任何异常按拒绝处理（fail closed）。

`backend/src/agent_platform/routers/workspace_root.py` 改为返回
`manager.file_root(user["id"])`，沙箱模式下文件抽屉根路径为 `/workspace`。

AgentScope 的 `/workspace/directories`、`/workspace/files` 已经通过
`workspace.get_backend()` 访问，切换到沙箱后端后自动生效，不另写文件 API。

### 4.5 生命周期

`backend/src/agent_platform/spaces.py::remove_space_dir`：

```python
await manager.close(space_id)
await manager.purge(space_id)
shutil.rmtree(root, ignore_errors=True)
```

`SpacedLocalWorkspaceManager.purge()` 为 no-op，保证调用点统一。空间目录仍在
backend 侧删除；本地 pvc 模式下 backend 与沙箱共用同一个命名卷，删除的是
同一份数据。

自动创建的空置空间清理（`list_spaces`）复用同一个 `remove_space_dir`，因此
同样会 purge。

临时会话当前没有平台侧删除入口，走 AgentScope 的
`DELETE /sessions/{id}`；本轮不包装该路由，残留的 paused sandbox 留待
Phase 3 的清理任务处理。

## 5. 配置

`backend/src/agent_platform/config.py` 新增：

```python
sandbox_backend: Literal["local", "opensandbox"] = "local"
sandbox_domain: str = "opensandbox-server:8090"
sandbox_protocol: Literal["http", "https"] = "http"
sandbox_api_key: str = ""
sandbox_image: str = "python:3.11-slim"
sandbox_mount_mode: Literal["pvc", "host"] = "pvc"
sandbox_volume_name: str = "agent-platform-backend-data"
sandbox_volume_workspaces_subpath: str = "workspaces"
sandbox_host_workspace_root: str = ""
sandbox_timeout_seconds: int = 1800
sandbox_ttl: float = 3600
sandbox_gateway_port: int = 5600
sandbox_request_timeout_seconds: float = 600
```

说明：

- `sandbox_domain` 是 OpenSandbox **server** 地址，不是沙箱容器地址；
- OpenSandbox PVC 卷名必须符合 DNS-1123（不允许下划线），因此 compose 显式
  命名为 `agent-platform-backend-data`；已有数据通过一次性复制命令迁移；
- `sandbox_image` 默认使用上游的 `python:3.11-slim`。本地若无法访问
  Docker Hub，在 `.env` 中改为本机已有镜像（例如
  `python:3.12-slim-bookworm`）或镜像站地址；
- `sandbox_volume_workspaces_subpath` 必须与 backend 的
  `WORKSPACE_DIR` 相对 `DATA_DIR` 的位置一致，默认 `workspaces`。

`.env.example`（根目录与 `backend/.env.example`）补充 `SANDBOX_*` 段，
注明生产环境必须设置 `SANDBOX_API_KEY`。

## 6. 本地 compose

`docker-compose.yml` 新增（默认不启动，需 `--profile sandbox`）：

```yaml
opensandbox-server:
  profiles: ["sandbox"]
  image: sandbox-registry.cn-zhangjiakou.cr.aliyuncs.com/opensandbox/server:release-1.3.0
  environment:
    SANDBOX_CONFIG_PATH: /etc/opensandbox/config.toml
    OPENSANDBOX_INSECURE_SERVER: "YES"   # 仅本地无 api_key 时使用
  volumes:
    - /var/run/docker.sock:/var/run/docker.sock
    - opensandbox_state:/root/.opensandbox
    - ./docker/opensandbox/config.toml:/etc/opensandbox/config.toml:ro
  extra_hosts:
    - "host.docker.internal:host-gateway"
  ports:
    - "${SANDBOX_SERVER_PORT:-8090}:8090"
```

backend 服务增加对应 `SANDBOX_*` 环境变量和
`extra_hosts: host.docker.internal:host-gateway`。不添加 `depends_on`：
profile 未启用时服务不存在，backend 默认仍走 local。

新增 `docker/opensandbox/config.toml`：

```toml
[server]
host = "0.0.0.0"
port = 8090

[proxy]
resolve_internal = false

[runtime]
type = "docker"
execd_image = "sandbox-registry.cn-zhangjiakou.cr.aliyuncs.com/opensandbox/execd:v1.1.0"

[store]
type = "sqlite"
path = "/root/.opensandbox/opensandbox.db"

[docker]
network_mode = "bridge"
host_ip = "host.docker.internal"
port_range_min = 40000
port_range_max = 60000
pids_limit = 4096

[ingress]
mode = "direct"
```

`[proxy] resolve_internal = false` 与 `[docker] host_ip` 是 server 运行在
容器内时的必需项：server 通过挂载的 Docker socket 创建沙箱，但 backend
访问沙箱端口要走宿主机映射地址。

## 7. 文件改动清单

| 文件 | 改动 |
| --- | --- |
| `backend/pyproject.toml` | 增加 `workspace-opensandbox` extra 与 `opensandbox>=1.3,<2`；更新 `uv.lock` |
| `backend/src/agent_platform/config.py` | 新增 `sandbox_*` 配置 |
| `backend/src/agent_platform/workspace_manager.py` | 抽出公共路径函数；新增 `file_root` / `file_workspace_root` / `is_file_path_allowed` / `purge` |
| `backend/src/agent_platform/sandbox_workspace.py` | 新增 `MountedOpenSandboxWorkspace` 与 `PlatformOpenSandboxWorkspaceManager` |
| `backend/src/agent_platform/runtime.py` | 用 `build_workspace_manager(settings)` 选择 Manager |
| `backend/src/agent_platform/middleware.py` | 路径判断下沉到 Manager |
| `backend/src/agent_platform/routers/workspace_root.py` | 返回 `manager.file_root()` |
| `backend/src/agent_platform/spaces.py` | `remove_space_dir` 增加 `purge` |
| `docker-compose.yml` | 新增 `opensandbox-server` profile、backend 环境变量 |
| `docker/opensandbox/config.toml` | 新增 server 配置 |
| `.env.example` / `backend/.env.example` | 新增 `SANDBOX_*` 说明 |
| `backend/tests/test_sandbox_workspace.py` | 新增单元测试 |
| `backend/tests/test_workspace_manager.py` | 补充路径守卫/生命周期测试 |

## 8. 测试与验收

### 单元测试

- 工厂：`sandbox_backend=local` 返回本地 Manager，`opensandbox` 返回沙箱 Manager；
- `workspace_id` → `workdir`：空间 `/<space>`，临时会话 `/_default/<session>`；
- `Volume` 规格：pvc 的 `claim_name`、`sub_path`、`mount_path`、`read_only`；
- 路径守卫：`/workspace` 内放行，`/workspace-evil`、`..`、NUL 拒绝；
- `purge` 调用 `kill_sandbox`（mock OpenSandbox SDK）；
- 现有 local 管理器与空间 API 测试全部保持通过。

### 集成测试（`pytest -m integration`，未配置服务器时 skip）

- 启用 `SANDBOX_BACKEND=opensandbox` 后创建临时会话；
- 沙箱内创建的文件在 backend 文件 API 可见，反向亦然；
- 同一空间的两个会话共享文件；
- 跨用户访问返回 403；
- 删除空间后对应 sandbox 不再存在。

### 验收标准

- 默认配置（`SANDBOX_BACKEND=local`）行为与现在完全一致；
- `docker compose --profile sandbox up` 能启动 OpenSandbox server；
- 切到 `opensandbox` 后，文件抽屉根路径显示 `/workspace`，可上溯到用户根，
  不能跨用户；
- 管理端把权限模式设为“跳过权限检查”，新建会话后工具不再弹权限确认；
- 删除空间后对应 sandbox 被 kill，目录被删除。

## 9. 风险与已知限制

| 风险 | 处理 |
| --- | --- |
| 上游 2.0.12 不暴露 `volumes` | 平台子类 + 固定版本 + 关键字参数测试 |
| 首次 bootstrap 耗时数分钟 | 同步创建可接受；Phase 3 做镜像预热/异步 provisioning |
| 首次 bootstrap 持有 manager 全局锁，阻塞其他会话 | Phase 1 单用户开发可接受；Phase 2 用预构建镜像/异步 provisioning 解决 |
| Docker Hub 不可达 | `SANDBOX_IMAGE` 配置为本机已有镜像或镜像站 |
| 旧沙箱无卷挂载 | 首次启用前清理旧 sandbox；metadata 标记可在后续版本加入 |
| 临时会话删除残留 paused sandbox | Phase 3 清理任务；空间删除已覆盖 |
| Docker 命名卷 `subPath` 不存在 | 创建沙箱前在 backend 侧 mkdir |
| NFS root squash / uid | Phase 2 部署时统一 uid 或 `no_root_squash` |
| 多 backend 副本 | 暂不支持水平扩容 |

## 10. 参考资料

- [OpenSandbox 沙箱服务接入方案](../../operations/opensandbox-integration-plan.md)
- [OpenSandbox server compose 示例](https://github.com/opensandbox-group/OpenSandbox/blob/main/server/docker-compose.example.yaml)
- [OpenSandbox Python SDK](https://open-sandbox.ai/sdks/python)
- [AgentScope PR #2198: expose OpenSandbox volumes](https://github.com/agentscope-ai/agentscope/pull/2198/files)
