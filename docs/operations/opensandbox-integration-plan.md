# OpenSandbox 沙箱服务接入方案

> 记录时间：2026-12-04
> 状态：Phase 1 已实施（本地 pvc 模式）
> 关联文档：[存储与数据卷](storage-and-volumes.md)

## 1. 目标

为平台接入 OpenSandbox 沙箱服务，使智能体可以在隔离容器中执行命令和文件操作，从而安全地使用 `permission_mode=bypass`（跳过权限检查）。

同时满足：

- 默认可以在本地启动 OpenSandbox；
- 生产环境可以把沙箱服务部署到其他服务器；
- 某次对话所属的空间/会话目录挂载到沙箱容器内，智能体读写的就是平台的工作区数据；
- 不改变现有“用户 → 空间/临时会话”的目录语义和文件浏览边界。

## 2. 核实结论

| 项 | 结论 |
| --- | --- |
| AgentScope 沙箱后端 | 当前锁定的 **2.0.12 已内置** `OpenSandboxWorkspace` / `OpenSandboxWorkspaceManager`（`agentscope.workspace._opensandbox`、`agentscope.app.workspace_manager._opensandbox_workspace_manager`） |
| OpenSandbox SDK | 后端镜像尚未安装 `opensandbox`，`backend/pyproject.toml` 也未启用 `agentscope[workspace-opensandbox]` |
| 远程沙箱 | **支持**。Manager 和 Workspace 都有 `domain`、`protocol`、`api_key` 参数，SDK 通过 `ConnectionConfig(domain=..., protocol=..., api_key=...)` 连接远程服务 |
| 卷挂载 | OpenSandbox 服务端支持 `host`（宿主机 bind mount）、`pvc`（Docker 命名卷）、`ossfs`（对象存储）三种卷；`Volume` 支持 `mountPath`、`readOnly`、`subPath` |
| AgentScope 是否暴露卷 | **2.0.12 未暴露** `volumes` 参数；上游 PR #2198 才增加。需要在平台侧做一个小扩展 |
| 跳过权限检查 | 平台已有：`AgentPreset.permission_mode` 支持 `bypass`，管理端已有“跳过权限检查（仅限受信/沙箱环境）”选项，不需要新增 UI |
| 文件浏览 API | AgentScope 的 `/workspace/directories`、`/workspace/files` 通过 `workspace.get_backend()` 访问，切换到沙箱后端后自动生效 |

真正的改动集中在：**依赖与镜像、卷挂载、路径守卫、生命周期清理**。

## 3. 推荐拓扑

```text
┌─────────────────────┐        HTTP(S) + API Key        ┌──────────────────────┐
│ backend 容器         │ ──────────────────────────────> │ OpenSandbox server   │
│  WorkspaceManager    │                                 │  (本地或远程服务器)    │
│  /app/data/workspaces│                                 │  创建 sandbox 容器     │
└─────────┬───────────┘                                 └──────────┬───────────┘
          │                                                        │
          │  同一份存储（Docker 命名卷 / NFS）                        │
          └──────────────────────┬─────────────────────────────────┘
                                 ▼
                    sandbox 容器内 /workspace
                    = workspaces/<user_id>
```

### 3.1 挂载映射

| 会话类型 | `workspace_id` | 沙箱内挂载 | 沙箱内工作目录 |
| --- | --- | --- | --- |
| 空间会话 | `<space_id>` | `workspaces/<user_id>` → `/workspace` | `/workspace/<space_id>` |
| 临时会话 | `tmp_<session_id>` | `workspaces/<user_id>` → `/workspace` | `/workspace/_default/<session_id>` |

保留现有语义：

- 会话默认打开自己的工作区/空间；
- 文件抽屉可以向上浏览到 `/workspace`（用户级），不能再往上；
- 不同用户之间仍然隔离；
- 空间内多个会话共享同一目录和同一 sandbox（AgentScope 缓存按 `workspace_id`）。

> 更严格的可选方案：空间目录读写挂到 `/workspace`，用户根只读挂到 `/user`，智能体只能写当前空间。但文件抽屉要同时允许两个根，复杂度更高，一期不做。

### 3.2 本地与生产

**本地 / 单机（Windows + Docker Desktop）**

- 使用 `pvc` 模式，挂 compose 的 `agent-platform-backend-data` 命名卷，`subPath=workspaces/<user_id>`；
- 给卷固定名字，避免 compose 项目名前缀变化：
  ```yaml
  volumes:
    backend_data:
      name: agent-platform-backend-data
  ```
- OpenSandbox server 通过 compose profile 启动（或 `uvx opensandbox-server`），挂 `/var/run/docker.sock`；
- server 容器化时配置 `[docker] host_ip = "host.docker.internal"`，否则返回的 sandbox 端点 backend 访问不到；
- backend 通过 `opensandbox-server:8090` 或 `host.docker.internal:8090` 连接。

**生产 / 远程沙箱服务器**

```env
SANDBOX_BACKEND=opensandbox
SANDBOX_DOMAIN=sandbox.example.com:8090
SANDBOX_PROTOCOL=https
SANDBOX_API_KEY=...
SANDBOX_MOUNT_MODE=host
SANDBOX_HOST_WORKSPACE_ROOT=/srv/agent-platform/workspaces
```

同时：

- backend 和 sandbox 宿主机挂载同一份 NFS/Ceph 到同一路径；
- OpenSandbox 配置限制可挂载路径：
  ```toml
  [storage]
  allowed_host_paths = ["/srv/agent-platform/workspaces"]
  ```
- `[server] api_key` 必填，前置 TLS 反向代理；
- `[docker] host_ip` 填 backend 能访问到的地址；
- 防火墙放行 backend → OpenSandbox API、backend → sandbox exec 端口；
- 不要把 Docker socket 暴露给 sandbox 容器，只给 OpenSandbox server。

> 远程模式下“挂载 backend 本地盘”做不到：卷路径是在 **sandbox 宿主机** 上解析的。因此远程部署的前提是共享存储。

## 4. 改动清单

### 4.1 依赖与镜像

`backend/pyproject.toml`：

```toml
dependencies = [
  "agentscope[storage-sql,storage-redis,vdb-qdrant,workspace-opensandbox]>=2.0.12,<2.1",
  "opensandbox>=1.3,<2",
  ...
]
```

然后执行 `uv lock`。当前 `docker/backend.Dockerfile` 使用 `uv sync --frozen`，不改锁文件会在构建时失败。

建议构建专用 sandbox 镜像，而不是使用默认的 `python:3.11-slim`：

- 预装 `curl`、`ca-certificates`、`ripgrep`、`uv`；
- 预装 `nodejs/npm`（平台预设里有 `npx` 启动的 MCP，否则沙箱内 MCP 起不来）；
- 预装常用 MCP 包；
- 预装固定版本的 `agentscope`，避免每次 bootstrap 从 PyPI 拉最新版；
- 最好把 `/root/.agentscope` 的 gateway venv/script 预置，跳过首次 bootstrap。

默认镜像首次启动要执行 `apt-get + uv + pip install`，可能耗时几分钟，且依赖外网。

### 4.2 配置项

`backend/src/agent_platform/config.py`：

```python
sandbox_backend: Literal["local", "opensandbox"] = "local"
sandbox_domain: str = "opensandbox-server:8090"  # 本地: 127.0.0.1:8090 / 远程: sandbox.example.com:8090
sandbox_protocol: Literal["http", "https"] = "http"
sandbox_api_key: str = ""
sandbox_image: str = "python:3.11-slim"
sandbox_mount_mode: Literal["pvc", "host"] = "pvc"
sandbox_volume_name: str = "agent-platform-backend-data"   # pvc 模式
sandbox_volume_workspaces_subpath: str = "workspaces"       # 单独挂载 workspaces 卷时置空
sandbox_host_workspace_root: str = "/srv/agent-platform/workspaces"  # host 模式，沙箱宿主机路径
sandbox_timeout_seconds: int = 1800
sandbox_ttl: float = 3600
sandbox_gateway_port: int = 5600
sandbox_request_timeout_seconds: float | None = 600  # 单次 OpenSandbox API 请求超时
```

`.env.example` 同步补充，注释写清楚：`SANDBOX_DOMAIN` 是 OpenSandbox 服务地址，不是 sandbox 容器地址。

### 4.3 平台侧 WorkspaceManager

新增 `backend/src/agent_platform/workspace/sandbox/workspace.py`，包含两个类。

**`MountedOpenSandboxWorkspace(OpenSandboxWorkspace)`**

- 构造时传入 `workspace_subpath`，在 `super().__init__()` 之后把 `self.workdir` 改成 `/workspace/<subpath>`；
- 重写 `_create_sandbox()`，在 `Sandbox.create(...)` 里增加：

```python
volumes=[
    Volume(
        name=f"ws-{user_id}-{workspace_id}",
        pvc=PVC(claimName=self._volume_name),   # 或 host=Host(path=self._host_root)
        subPath=self._volume_subpath,           # workspaces/<user_id>
        mountPath="/workspace",
        readOnly=False,
    ),
]
```

- 其余逻辑复用上游，不复制整份文件；固定 AgentScope 版本，并加测试防止上游签名变化。

**`PlatformOpenSandboxWorkspaceManager(OpenSandboxWorkspaceManager)`**

- 复用现有 `SpacedLocalWorkspaceManager._workspace_parts()` 的映射规则（空间 / `tmp_` 临时会话），建议把这段抽成公共函数；
- 重写 `_build_and_start()`，构造上面的 `MountedOpenSandboxWorkspace`；
- 增加 `file_root(user_id)` → `/workspace`；
- 增加 `file_workspace_root(user_id, workspace_id)` → `/workspace/<space>`；
- 增加 `purge(workspace_id)`：按 metadata 找到 sandbox 并 `kill()`。上游 `close()` 只是 `pause()`，空间删除时不能只 pause。

### 4.4 路径守卫与文件浏览

当前 `backend/src/agent_platform/api/middleware.py` 和 `api/workspace_root.py` 直接用本地 `os.path.realpath` 判断路径是否在用户目录下。沙箱模式下路径是容器内 POSIX 路径，本地 realpath 没有意义。

把判断下沉到 manager：

```python
manager.file_root(user_id)                 # local: /app/data/workspaces/<uid>；sandbox: /workspace
manager.is_file_path_allowed(user_id, workspace_id, path)
```

- local 实现保持现有 realpath + commonpath；
- sandbox 实现使用 `posixpath.normpath`，要求路径落在 `/workspace` 下；
- `/api/workspace/root` 返回 `manager.file_root(user_id)`；
- 异常一律按拒绝处理（fail closed）。

AgentScope 自己的 `/workspace/directories`、`/workspace/files` 已经通过 `workspace.get_backend()` 访问，沙箱后端会自动生效，不需要另写一套文件 API。

### 4.5 权限模式

管理端已经能选 `bypass`，不需要新增 UI。建议增加服务端约束：

- `permission_mode=bypass` 时要求 `sandbox_backend=opensandbox`，否则拒绝保存预设/创建会话；
- 这样“跳过权限检查”只在沙箱隔离下可用，避免在本地工作区误开。

注意：会话的 `permission_context` 是建会话时写入的，**已有会话不会因为修改预设而自动变成 bypass**，只有新建会话生效。

### 4.6 空间 / 会话生命周期

- 新建空间、临时会话前，先在共享存储上 `mkdir -p` 用户/空间目录，保证沙箱挂载时目录存在；
- 删除空间时：先 `manager.close(space_id)`，再 `manager.purge(space_id)` kill 沙箱，最后删除目录；
- 临时会话如果有删除入口，同样要 purge；
- 后端重启后，AgentScope 通过 `agentscope.workspace.id` metadata 重新 attach，不需要自己存 sandbox id。

### 4.7 测试

单元测试：

- 空间/临时会话的 `workspace_id` → 挂载子路径、`workdir` 映射；
- `Volume` 规格（pvc/host、subPath、mountPath、readOnly）；
- 路径守卫：`/workspace` 内放行、`/workspace-evil` 和 `..` 拒绝；
- `sandbox_backend=local` 时仍走原管理器；
- `bypass` 在本地模式下被拒绝。

集成测试（本地 OpenSandbox）：

- 新建临时会话，backend 写入的文件在沙箱 `/workspace` 可见；
- 沙箱内创建的文件在 backend 文件 API 可见；
- 空间内两个会话共享文件；
- 跨用户访问返回 403；
- 删除空间后 sandbox 被 kill。

### 4.8 验收标准

- 文件抽屉在沙箱模式下根路径显示 `/workspace`，可上溯到用户根，不能跨用户；
- 管理端把智能体权限模式设为“跳过权限检查”，新建会话后工具执行不再弹权限确认；
- 本地 `docker compose --profile sandbox up` 可启动 OpenSandbox，backend 切换配置即可使用；
- 远程只改 `SANDBOX_DOMAIN/PROTOCOL/API_KEY` 和共享存储配置，不需要改代码；
- 删除空间后对应 sandbox 不再残留。

## 5. 风险与限制

| 风险 | 处理 |
| --- | --- |
| AgentScope 2.0.12 不暴露 `volumes` | 平台侧子类 + 固定版本；跟踪上游 PR #2198，升级后删除子类 |
| 首次 bootstrap 耗时几分钟 | 预构建 sandbox 镜像，预置 uv/agentscope/gateway；或异步 provisioning |
| 远程 sandbox 端点不可达 | 配置 `host_ip` / ingress / TLS，先做连通性自检 |
| `close()` 只是 pause | 空间删除、临时会话清理显式 `kill()` |
| NFS root squash / uid | sandbox 默认 root；NFS 需 `no_root_squash` 或统一 uid |
| Docker 命名卷 `subPath` 兼容性 | 低版本 Docker 回退 host 挂载 |
| MCP 需要 node/npx | sandbox 镜像必须安装 Node |
| bypass 误删文件 | 沙箱只挂用户目录，风险限制在该用户；仍建议备份 + deny 规则 |
| 多 backend 副本 | 本地/共享存储没有跨节点锁，暂不支持水平扩容 |
| 首次 bootstrap 持有 manager 全局锁，阻塞其他会话 | bootstrap 在 manager 全局锁内执行，首次创建会阻塞同一进程内其他会话的 get_workspace；Phase 1 单用户开发可接受，Phase 2 用预构建镜像/异步 provisioning 解决。 |
| 单独挂载 workspaces 卷 | 单独挂载 workspaces 卷（storage-and-volumes §3.3）时，必须把 SANDBOX_VOLUME_NAME 指向该 workspaces 卷，并将 SANDBOX_VOLUME_WORKSPACES_SUBPATH 置空；Phase 1 默认假设单一 data 卷。 |

## 6. 实施阶段

**Phase 1：本地可用**

依赖 + 配置开关 + `MountedOpenSandboxWorkspace` / Manager + pvc 挂载 + 路径守卫 + 本地 OpenSandbox compose profile。

Phase 1 操作步骤：

0. 从旧版本升级时，先执行 docker compose stop backend，避免复制到写入中的卷。
   然后把旧卷数据复制到新卷：
   docker volume create agent-platform-backend-data
   docker run --rm -v agent-platform_backend_data:/from \
     -v agent-platform-backend-data:/to \
     alpine sh -c 'cp -a /from/. /to/'
   （全新部署可跳过；旧卷仍保留，确认无误后再删除。）
1. 在 .env 设置 SANDBOX_BACKEND=opensandbox；本机 Docker Hub 不可达时
   同时设置 SANDBOX_IMAGE=python:3.12-slim-bookworm。
2. 启动：docker compose --profile sandbox up -d --build
3. 验收：docker compose exec -e SANDBOX_BACKEND=opensandbox backend
   python scripts/verify_opensandbox.py

**Phase 2：生产远程**

sandbox 镜像预构建 + host/NFS 挂载 + 远程 domain/TLS/api_key + purge 生命周期 + 权限 gate。

**Phase 3：体验与运维**

bootstrap 预热或异步 provisioning、监控/配额、sandbox 残留清理、文档更新。

默认保持 `SANDBOX_BACKEND=local`，通过 `.env` 切到 `opensandbox`；本地用 compose profile 启动 OpenSandbox server，生产只改 domain/api_key/挂载配置，不改代码。

## 7. 参考资料

- [OpenSandbox Host Volume Mount 示例](https://github.com/comqx/OpenSandbox/blob/main/docs/examples/host-volume-mount.md)
- [OpenSandbox Volume Backends](https://deepwiki.com/alibaba/OpenSandbox/6.2-volume-backends)
- [OpenSandbox 配置文档](https://open-sandbox.ai/getting-started/configuration)
- [OpenSandbox Python SDK](https://open-sandbox.ai/sdks/python)
- [AgentScope PR #2198: expose OpenSandbox volumes](https://github.com/agentscope-ai/agentscope/pull/2198/files)
- [AgentScope Workspace 文档](https://docs.agentscope.io/zh/versions/2.0.6/building-blocks/workspace/run-workspace)
