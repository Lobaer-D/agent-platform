# OpenSandbox 沙箱使用与配置教程

> 适用版本：Phase 1（本机 Docker + pvc 模式）
> 更新时间：2026-12-07
> 关联文档：[使用说明](../使用说明.md)、[存储与数据卷](storage-and-volumes.md)

## 1. 当前运行状态

本机已完成以下配置：

| 项目 | 值 |
| --- | --- |
| 沙箱后端 | `SANDBOX_BACKEND=opensandbox` |
| 沙箱镜像 | `agent-platform-sandbox:latest`（内置国内镜像源） |
| OpenSandbox server | `opensandbox-server:8090`（compose 网络） |
| 宿主机端口 | `127.0.0.1:8090`（仅本机可访问） |
| 工作区卷 | `agent-platform-backend-data` |
| 挂载模式 | `pvc` |

backend、admin-web、user-web、postgres、redis、opensandbox-server 均已在运行。

## 2. 架构

```text
浏览器
  │
  ▼
backend 容器 ── HTTP ──► opensandbox-server 容器 ── docker.sock ──► 沙箱容器
  │                         (127.0.0.1:8090)                         │
  │                                                                  │
  └──────────── agent-platform-backend-data 命名卷 ─────────────────┘
                sandbox 内 /workspace = workspaces/<user_id>
```

- backend 通过 compose 网络访问 `opensandbox-server:8090`；
- server 通过挂载的 Docker socket 创建/暂停/销毁沙箱；
- 沙箱把命名卷的 `workspaces/<user_id>` 挂到 `/workspace`；
- 空间会话路径：`/workspace/<space_id>`；临时会话：`/workspace/_default/<session_id>`；
- 文件抽屉通过沙箱后端访问 `/workspace`，无需 backend 直接读沙箱文件。

### 2.1 创建与回收时机

```text
创建会话              → 0 个沙箱
首轮聊天（纯对话）     → 仍为 0 个沙箱
首次 shell / 文件操作  → 创建沙箱（LazyOpenSandboxBackend 触发）
后续访问              → 复用缓存，必要时 resume
空闲 TTL 到期         → pause（保留卷）
删除临时会话          → kill 沙箱 + 删除 _default/<session>
删除空间              → close + purge 所有关联沙箱
```

- `SANDBOX_RUNTIME_MODE=full`（默认）下，预设里声明了 MCP 或技能时，首轮准备需要从沙箱读取工具/技能清单，因此会在首轮创建；纯聊天且无预设工具的会话保持冷态。
- `SANDBOX_RUNTIME_MODE=hybrid` 下，MCP/技能在 backend 本地加载，沙箱不启动 gateway，也不参与首轮准备。会话创建、打开页面、第一轮“你好”都不会创建沙箱；第一次调用 Read/Write/Edit/Glob/Grep/Bash 时才创建裸执行沙箱。backend 与沙箱把同一份工作区挂在同一绝对路径（`<WORKSPACE_DIR>/<user>`）：同机用命名卷，跨机用 NFS + host bind，所以不需要路径翻译。详见 [sandbox-volume-sharing.md](sandbox-volume-sharing.md)。
- `SANDBOX_LIFETIME_SECONDS` 是服务端最大寿命，`SANDBOX_TIMEOUT_SECONDS` 是就绪/连接超时，`SANDBOX_TTL` 是空闲暂停时间。
- `SANDBOX_ISOLATION=per_user`（默认）时，同一用户的临时会话共用 `_shared` 工作区与沙箱：会话私有文件仍在 `sessions/<session_id>/`，删除单个会话只清理该子目录，不会 kill 共享沙箱。显式创建的空间仍是独立工作区/沙箱。共享模式下没有会话级 OS 隔离，只适合“个人助理”场景。该设置只影响新会话；已有会话保留创建时的 `workspace_id`。
- `SANDBOX_PREWARM_ENABLED=true` 且为 `per_user` 模式时，创建会话后在后台 `get_workspace` + `ensure_initialized()` 预热该用户的 `_shared` 沙箱，首轮聊天通常只需等待剩余创建/恢复时间。`per_session` 模式的 workspace_id 在会话创建后才确定，且卷子路径随用户变化，无法安全匿名预热，因此不启用。
- `SANDBOX_MAX_RUNNING_PER_USER` / `SANDBOX_MAX_RUNNING_GLOBAL` 为 0 时不限制；超限时沙箱创建被拒绝，错误会作为工具调用错误返回给会话。`SANDBOX_CREATE_MAX_CONCURRENCY` 限制同时启动的容器数，超出的创建排队。多副本下计数为近似值。
- 配置 `REDIS_URL` 后，`initialize()` 会持有 `agent-platform:sandbox-lease:<workspace_id>` 租约，避免两个副本同时创建同一 workspace 的沙箱；`SANDBOX_LEASE_TTL_SECONDS` 自动续租，`SANDBOX_LEASE_WAIT_SECONDS` 超时后降级为无租约创建。Redis 不可用不会阻断会话。

## 3. 启动与停止

### 3.1 启动（沙箱模式）

```bash
# 根目录
docker compose --profile sandbox up -d --no-build
docker compose --profile sandbox ps
```

如果镜像尚未构建：

```bash
docker compose build backend
docker build -f docker/sandbox.Dockerfile -t agent-platform-sandbox:latest .
docker compose --profile sandbox up -d
```

### 3.2 查看状态与日志

```bash
docker compose --profile sandbox ps
docker compose logs -f backend
docker compose logs -f opensandbox-server
curl http://localhost:8000/health
```

### 3.3 停止

```bash
docker compose --profile sandbox down      # 保留数据卷
# 不要随意加 -v，会删除数据库与工作区
```

### 3.4 切回本地模式

编辑根目录 `.env`：

```bash
SANDBOX_BACKEND=local
```

然后重建 backend：

```bash
docker compose --profile sandbox up -d --no-build backend
```

## 4. 配置项

根目录 `.env` 中的 `SANDBOX_*` 会由 compose 传给 backend。

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `SANDBOX_BACKEND` | `local` | `local`：工具在 backend 进程内执行；`opensandbox`：在隔离容器内执行 |
| `SANDBOX_DOMAIN` | `opensandbox-server:8090` | OpenSandbox **server** 地址，不是沙箱容器地址 |
| `SANDBOX_PROTOCOL` | `http` | 远程部署建议 `https` |
| `SANDBOX_API_KEY` | 空 | 生产/远程必须设置；本地为空时依赖 `OPENSANDBOX_INSECURE_SERVER=YES` |
| `SANDBOX_IMAGE` | `python:3.11-slim` | 沙箱基础镜像；推荐 `agent-platform-sandbox:latest` |
| `SANDBOX_IMAGE_DIGEST` | 空 | 镜像内容标识（可用 registry digest）；标签内容变化时更新 |
| `SANDBOX_IMAGE_ROLLOUT` | `new_session` | 镜像变化后的重建策略：`manual` / `new_session` / `next_turn` |
| `SANDBOX_MOUNT_MODE` | `pvc` | `pvc`：命名卷；`host`：宿主机目录（远程 hybrid 推荐，需 server 配置 `[storage] allowed_host_paths`） |
| `SANDBOX_VOLUME_NAME` | `agent-platform-backend-data` | 必须符合 DNS-1123（小写字母/数字/连字符，不能有下划线） |
| `SANDBOX_VOLUME_WORKSPACES_SUBPATH` | `workspaces` | 卷内工作区子目录；必须与 `WORKSPACE_DIR` 相对 `DATA_DIR` 的位置一致 |
| `SANDBOX_HOST_WORKSPACE_ROOT` | 空 | `host` 模式的宿主机根目录 |
| `SANDBOX_TIMEOUT_SECONDS` | `1800` | 沙箱就绪/连接/恢复超时；不是沙箱寿命 |
| `SANDBOX_LIFETIME_SECONDS` | `86400` | 沙箱最大寿命（OpenSandbox `timeout`）；必须大于 TTL |
| `SANDBOX_LAZY_CREATE` | `true` | 首次真实沙箱操作时才创建；无 MCP/技能预设的纯聊天会话保持冷态 |
| `SANDBOX_RUNTIME_MODE` | `full` | `full`：MCP/技能/工具都在沙箱内（预设含工具时首次访问即创建）；`hybrid`：MCP/技能在 backend，沙箱只做文件/Shell 执行，第一次调用内置工具才创建。`hybrid` 要求 backend 与沙箱看到同一份工作区：同机用 `pvc`，跨机用 NFS + `host`（见 [volume-sharing](sandbox-volume-sharing.md)） |
| `SANDBOX_ISOLATION` | `per_user` | `per_user`：同一用户临时会话共用一个 `_shared` 沙箱（显式空间仍独立）；`per_session`：每个临时会话一个沙箱。仅 OpenSandbox 生效 |
| `SANDBOX_PREWARM_ENABLED` | `true` | `per_user` 模式下创建会话后后台预热共享沙箱；`per_session` 模式无效 |
| `SANDBOX_PREWARM_MAX_CONCURRENCY` | `2` | 同时进行的预热构建上限 |
| `SANDBOX_MAX_RUNNING_PER_USER` | `0` | 每用户 running + creating 沙箱上限；0 表示不限 |
| `SANDBOX_MAX_RUNNING_GLOBAL` | `0` | 全局 running + creating 沙箱上限；0 表示不限 |
| `SANDBOX_CREATE_MAX_CONCURRENCY` | `4` | 同时进行的沙箱创建（容器启动）上限 |
| `SANDBOX_LEASE_TTL_SECONDS` | `120` | 跨副本创建租约 TTL（需 `REDIS_URL`） |
| `SANDBOX_LEASE_WAIT_SECONDS` | `300` | 等待其他副本释放租约的最长时间，超时降级为无租约创建 |
| `SANDBOX_TTL` | `3600` | 沙箱缓存空闲 TTL；到期 `pause`，不是 kill |
| `SANDBOX_REAPER_ENABLED` | `true` | 定时回收无会话的临时工作区与 `tmp_*` 沙箱 |
| `SANDBOX_REAPER_INTERVAL_SECONDS` | `3600` | 回收扫描间隔 |
| `SANDBOX_REAPER_RETENTION_SECONDS` | `604800` | 孤儿保留期（默认 7 天） |
| `SANDBOX_REAPER_DRY_RUN` | `false` | 只记录不删除，便于首次上线观察 |
| `SANDBOX_GATEWAY_PORT` | `5600` | 沙箱内 MCP gateway 端口 |
| `SANDBOX_REQUEST_TIMEOUT_SECONDS` | `600` | SDK 请求超时 |
| `SANDBOX_CACHE_VOLUME_NAME` | `agent-platform-sandbox-cache` | pvc 模式的共享缓存卷名（DNS-1123）；host 模式改用 `SANDBOX_HOST_CACHE_ROOT` |
| `SANDBOX_RESOURCE_CPU` | 空 | 沙箱 CPU 限制，如 `2` 或 `2000m`；留空用 OpenSandbox 默认 |
| `SANDBOX_RESOURCE_MEMORY` | 空 | 沙箱内存限制，如 `2Gi`；留空用 OpenSandbox 默认 |
| `SANDBOX_NETWORK_DEFAULT_ACTION` | 空 | 出站默认动作 `allow`/`deny`；留空不发送网络策略 |
| `SANDBOX_NETWORK_ALLOW` | 空 | 逗号分隔的允许出站域名/CIDR；设置后与默认拒绝配合 |
| `SANDBOX_CACHE_SUBPATH` | `users` | 缓存卷内的用户子目录前缀，实际挂载为 `users/<user_id>` |
| `SANDBOX_CACHE_MOUNT_PATH` | `/root/.cache` | 沙箱内缓存挂载点（npm / pip / uv 默认缓存目录） |
| `SANDBOX_CACHE_DIR` | `./data/sandbox-cache` | compose 中为 `/app/sandbox-cache`，backend 用它创建每用户子目录 |
| `SANDBOX_HOST_CACHE_ROOT` | 空 | `host` 模式的宿主机缓存根目录（代码会拼 `/<user_id>`）；留空则不挂载缓存 |
| `SANDBOX_SERVER_PORT` | `8090` | 宿主机映射端口（仅绑定 127.0.0.1） |

## 5. 沙箱镜像与安装源

### 5.1 推荐镜像

`agent-platform-sandbox:latest` 基于 `python:3.12-slim-bookworm`，已配置：

| 安装方式 | 镜像源 |
| --- | --- |
| `apt-get` | `https://mirrors.tuna.tsinghua.edu.cn/debian` |
| `pip` | `https://pypi.tuna.tsinghua.edu.cn/simple` |
| `npm` | `https://registry.npmmirror.com` |
| `uv` | `UV_DEFAULT_INDEX` / `UV_INDEX_URL` 指向清华 PyPI |

镜像内已预装 `curl`、`ca-certificates`、`git`、`ripgrep`、`nodejs`、`npm`、`uv`，并且**预烘焙了 AgentScope gateway 运行时**：

- `/root/.agentscope/_mcp_gateway_app.py`
- `/root/.agentscope/_glob_helper.py`
- `/root/.agentscope/.venv`（含 `fastapi`、`mcp`、`httpx2` 等 gateway 依赖与 `agentscope`）

AgentScope 只在 `_mcp_gateway_app.py` 不存在时才执行 bootstrap。预烘焙后，新沙箱直接启动 gateway，跳过 apt / uv / pip 安装，新沙箱从创建到 gateway 就绪从约 40 秒降到约 10 秒。

镜像还预装了常用 MCP 运行时，并把 npm 缓存指向共享缓存卷：

- `@amap/amap-maps-mcp-server@0.0.8` 全局安装，提供 `mcp-amap` 可执行文件；
- `NPM_CONFIG_CACHE=/root/.cache/npm`，与下文的共享缓存卷配合，缓存可跨沙箱复用。

因此管理端预设里的高德 MCP 应使用命令 `mcp-amap`（`args=[]`），而不是每次 `npx -y @amap/amap-maps-mcp-server`。`npx` 仍可用于镜像未预装的包，但首次调用会联网下载。

### 5.2 共享缓存卷

每个新沙箱都是全新容器，容器内的 `/root/.cache` 默认随容器销毁。为了让 MCP / npm / pip / uv 的下载结果跨沙箱复用，平台把命名为 `agent-platform-sandbox-cache` 的卷同时挂给 backend 和沙箱：

| 位置 | 挂载 |
| --- | --- |
| backend 容器 | `sandbox_cache:/app/sandbox-cache`（`SANDBOX_CACHE_DIR`） |
| 沙箱容器 | 同一卷的 `users/<user_id>` 子目录 → `/root/.cache` |

- 按用户子目录隔离，用户之间不共享缓存内容；
- subPath 目录必须存在，backend 在创建沙箱前用 `SANDBOX_CACHE_DIR` 创建它；
- `host` 模式改为挂 `SANDBOX_HOST_CACHE_ROOT/<user_id>`，留空则不挂缓存；
- 需要清空缓存时删除该卷即可：`docker volume rm agent-platform-sandbox-cache`（需先停掉相关容器）。

### 5.3 技能共享（每用户一份）

预设技能也按用户只存一份：

```
<workspace>/<user_id>/.skill-cache/<归档哈希>/<技能名>/
<workspace>/<user_id>/_default/<会话>/skills/<agent_id>/<技能名>/   ← 硬链接
```

- 解压后放入 `.skill-cache`，每个会话只创建**硬链接**目录树；
- 文件数据全用户共用一份，会话目录只占目录项（实测 4.3 MB 技能每个会话约 28 KB）；
- 技能包更新后归档哈希变化，会自动生成新版本并清理该技能的旧版本；
- 硬链接依赖 backend 与沙箱看到同一个文件系统：同机 `pvc` 命名卷，或跨机 NFS 共享目录（`hybrid` + `host`）。没有共享目录时自动回退到经 gateway 的 `install_skill`，功能不受影响；
- AgentScope 的 `SKILL.md` 里 `name:` 与安装目录名可能不同，匹配时两者都认，避免每个会话重复安装。

### 5.4 构建

```bash
# 仓库根目录
docker build -f docker/sandbox.Dockerfile -t agent-platform-sandbox:latest .
```

> 镜像必须存在于 **OpenSandbox server 所在机器的 Docker** 中。本机模式下两者共用同一个 Docker daemon，构建一次即可。

预烘焙的 agentscope 版本由 Dockerfile 中的 `AGENTSCOPE_VERSION` 控制，**必须与 `backend/uv.lock` 锁定的版本一致**。升级 agentscope 后要同步修改该 ARG 并重建镜像；`backend/tests/test_sandbox_image_version.py` 会在两者不一致时失败。

```bash
# 升级 agentscope 后
docker build \
  --build-arg AGENTSCOPE_VERSION=<uv.lock 中的版本> \
  -f docker/sandbox.Dockerfile -t agent-platform-sandbox:latest .
```

### 5.5 验证安装源

```bash
docker run --rm agent-platform-sandbox:latest sh -c '
  apt-get update -qq && apt-get install -y -qq jq && jq --version
  pip install -q six && python -c "import six; print(six.__version__)"
  npm ping
  uv --version
'
```

预期：`jq` 版本、`six` 版本、npm `PONG`、uv 版本均正常输出。

### 5.6 换成阿里云源

编辑 `docker/sandbox.Dockerfile`：

- apt：`https://mirrors.aliyun.com/debian`
- pip：`https://mirrors.aliyun.com/pypi/simple/`
- npm 保持 `https://registry.npmmirror.com`

重新构建并重启 backend 即可，无需改代码。

### 5.7 自制镜像

在 `docker/sandbox.Dockerfile` 中追加需要的系统包或 Python 包，重新构建并设置：

```bash
SANDBOX_IMAGE=agent-platform-sandbox:latest
```

注意：

- 镜像内必须保留 `sh`、`curl`、`ca-certificates`，AgentScope bootstrap 依赖它们；
- 不要修改 `/workspace` 的挂载约定；
- 镜像需要能被 server 拉取或已存在于本机。

## 6. 数据与目录

- 命名卷：`agent-platform-backend-data`
- 卷内结构：

```text
/app/data/
├── workspaces/<user_id>/
│   ├── <space_id>/              # 空间会话共享
│   └── _default/<session_id>/   # 临时会话
├── market-skills/
└── preset-skills/
```

- 沙箱内 `/workspace` 就是 `workspaces/<user_id>`；
- 文件抽屉根路径在沙箱模式下显示为 `/workspace`；
- 删除空间会 `close → purge(kill sandbox) → 删除目录`。

### 6.1 从旧卷升级

旧卷 `agent-platform_backend_data`（下划线）无法作为 OpenSandbox PVC 卷名。升级时先停后端并复制：

```bash
docker compose stop backend
docker volume create agent-platform-backend-data
docker run --rm -v agent-platform_backend_data:/from \
  -v agent-platform-backend-data:/to \
  python:3.12-slim-bookworm sh -c 'cp -a /from/. /to/'
docker compose --profile sandbox up -d --no-build
```

确认数据无误后再删除旧卷：

```bash
docker volume rm agent-platform_backend_data
```

## 7. 验收

### 7.1 服务健康

```bash
curl http://localhost:8000/health
docker compose --profile sandbox ps
```

### 7.2 容器内沙箱验收

```bash
docker compose exec backend python scripts/verify_opensandbox.py
```

预期：

```text
OK: /app/data/workspaces/<user_id>/<workspace_id>/roundtrip.txt
```

脚本会创建沙箱、写文件、校验共享卷、读回文件，最后 purge 沙箱并清理目录。

### 7.3 新建会话与首次访问（懒加载）

新建会话的 HTTP 请求只写 session 记录，立即返回（实测约 0.04 秒），前端马上显示会话。沙箱和预设 MCP/技能在**第一次访问该会话的工作区时**才创建：

- 打开会话页面时，前端会请求工作区状态、MCP 列表、技能列表；
- 或用户发送第一条消息时，聊天运行时解析工作区。

耗时参考：

| 阶段 | 实测 | 说明 |
| --- | --- | --- |
| 新建会话 | ~0.04s | 不再创建沙箱 |
| 创建沙箱 + 启动 gateway | ~11s | 预烘焙后 |
| 预设 `mcp-amap`（镜像预装） | ~1s | 直接启动全局二进制，不再 `npx` 下载 |
| 预设技能（首会话） | ~1s | 解压进 `.skill-cache` 后建硬链接 |
| 预设技能（后续会话） | <1s | 复用同一份解压结果，只建硬链接 |
| 首次工作区访问合计 | ~19s | 上列之和（首次访问还需若干次 gateway 往返） |
| 后续访问 | ~1s | 复用同一沙箱 |
| 预设 `npx` MCP（镜像未预装） | +10–30s | 首次下载；之后命中共享缓存会快一些 |

首次访问在后台进行，不阻塞页面渲染；第一条消息会等待工作区就绪（MCP 工具需要先启动）。常用 MCP 已预装在镜像中（5.1），共享缓存卷（5.2）承接镜像未预装包的下载结果，技能文件按用户只存一份（5.3）。

## 8. 智能体在沙箱内安装依赖

沙箱内直接执行即可：

```bash
apt-get install -y jq
pip install requests pandas
npm install -g some-cli
uv pip install --python /usr/local/bin/python3 requests
```

镜像已配置对应镜像源；如果智能体使用虚拟环境，`PIP_INDEX_URL` 环境变量仍会生效。

## 9. 常见问题

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| `422 claimName string_pattern_mismatch` | 卷名含下划线 | 使用 `agent-platform-backend-data` |
| `422 volumes[0].name string_too_long` | 卷标识超过 63 字符 | 已由哈希命名修复；不要回退旧实现 |
| 创建沙箱时报卷不存在 | 新卷未创建/未迁移 | 按 6.1 迁移 |
| bootstrap 卡住或失败 | 沙箱无法访问 apt/PyPI/astral.sh | 使用内置镜像源；检查网络与 `docker compose logs opensandbox-server` |
| 新建会话很快，但打开会话/发第一条消息要等 | `full` 模式下工作区按需创建（沙箱 + MCP/技能） | 属预期；预烘焙镜像约 11 秒，加上 MCP/技能约 19 秒。若希望首轮不等，切到 `SANDBOX_RUNTIME_MODE=hybrid` |
| 每会话技能目录很大 | 未启用/未命中共享技能缓存 | 确认 backend 与沙箱看到同一份工作区（同机 pvc，或跨机 NFS + host）；目录应只有约 28 KB，数据在 `.skill-cache` |
| 沙箱内 MCP 启动仍很慢 | 预设仍使用 `npx -y ...` | 改用镜像预装的 `mcp-amap` 等全局命令，或命中共享缓存 |
| 共享缓存目录不存在导致挂载失败 | 卷内 `users/<user_id>` 子目录未创建 | 确认 `SANDBOX_CACHE_DIR` 指向 backend 挂载的缓存卷，且 backend 有写权限 |
| backend 连不上 server | 地址用了 `localhost` | compose 内必须用 `opensandbox-server:8090` |
| 宿主机访问 8090 失败 | 端口只绑定 127.0.0.1 | 属预期；需要时用 `docker compose port` 或改绑定 |
| 升级后看不到旧工作区 | 卷名已变更 | 执行 6.1 迁移 |
| 残留沙箱容器 | 临时会话未删除 | `docker ps` 查看；空间删除会自动 purge |

## 10. 安全注意事项

- `opensandbox-server` 挂载了 `/var/run/docker.sock`，等同于宿主机 root 权限，**不要暴露到公网**。
- 本地端口已绑定 `127.0.0.1`；远程部署必须启用 TLS 与 `SANDBOX_API_KEY`。
- `OPENSANDBOX_INSECURE_SERVER=YES` 只允许用于本地无鉴权环境。
- 不要把 `SANDBOX_API_KEY`、服务器密码写入仓库或文档，使用 `.env`（已 gitignore）或密钥管理。

## 11. 相关文件

| 文件 | 作用 |
| --- | --- |
| `docker-compose.yml` | server profile、backend 环境变量、卷命名 |
| `docker/opensandbox/config.toml` | OpenSandbox server 配置 |
| `docker/sandbox.Dockerfile` | 沙箱基础镜像与镜像源 |
| `backend/scripts/verify_opensandbox.py` | 容器内验收脚本 |
| `backend/src/agent_platform/workspace/sandbox/workspace.py` | 沙箱工作区与 Manager |
| `backend/src/agent_platform/workspace/sandbox/hybrid.py` | `hybrid` 模式：本地 MCP/技能 + 懒加载执行沙箱 |
| `backend/src/agent_platform/workspace/preparation.py` | 首次访问时应用预设 MCP/技能 |
| `docs/使用说明.md` | 从部署到运维的完整使用说明 |
