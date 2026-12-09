# 远程沙箱数据卷共享（hybrid 模式）

> 记录时间：2026-12-09
> 适用版本：OpenSandbox `release-1.3.0`、AgentScope `2.0.12`
> 场景：backend 留在本机（Windows / Docker Desktop），`opensandbox-server`
> 与沙箱容器运行在另一台内网 Linux 服务器（示例 `192.168.1.85`）。
> 目标：让 backend 的文件面板与沙箱内的 `Read` / `Write` / `Bash`
> 看到**同一份工作区**，从而启用 `SANDBOX_RUNTIME_MODE=hybrid`。
>
> 相关的服务器示例文件在
> [`examples/remote-sandbox-85/`](examples/remote-sandbox-85/)，
> 可以直接对照复制。

---

## 0. 先看结论

| 你的情况 | 推荐方案 | 说明 |
| --- | --- | --- |
| backend 能搬到沙箱宿主机 | **方案 C：同机部署** | 不需要 NFS，backend 与沙箱直接挂同一个本地目录/命名卷，`hybrid` + `pvc` 即可 |
| backend 必须留在另一台机器，且能开 NFS | **方案 A：NFS（本文重点，已实测）** | backend 通过 NFS 读写工作区，沙箱通过 host bind 挂同一目录；两边路径一致 |
| 只能走 SMB/CIFS | 方案 B：SMB | 可行，但 Docker Desktop 的 CIFS 权限、硬链接、性能都更麻烦，需自行验证 |
| 不想改网络/存储 | **方案 D：full 模式** | 不需要共享目录，文件面板/技能/工具全部走沙箱；功能完整，只是文件操作多一跳网关 |

**如果只是想“先跑起来”，用 `full` 就够了，不必上 NFS。**
`hybrid` 的价值是：打开会话、纯聊天不创建沙箱；文件面板、上传/下载、技能安装
都在 backend 本地完成，第一次真正调用 shell/文件工具时才创建沙箱。

> 当前 `192.168.1.85` 的实际部署采用 **方案 A + host 挂载**：
> - NFS 导出 `/home/asd/agent-platform-data/{workspaces,sandbox-cache}`；
> - backend 用 `docker-compose.nfs.yml` 挂这两个导出；
> - 沙箱用 `SANDBOX_MOUNT_MODE=host` 直接 bind 远程宿主机目录；
> - `SANDBOX_RUNTIME_MODE=hybrid`。
>
> 为什么不直接用 pvc 挂 NFS？见 [3.5](#35-为什么沙箱用-host-而不是-pvc)。

---

## 1. 为什么 `hybrid` 需要共享目录

`full` 与 `hybrid` 的关键区别：

| 行为 | `full` | `hybrid` |
| --- | --- | --- |
| MCP | 在沙箱内启动 | 在 backend 本地加载 |
| 技能 | 在沙箱内安装/读取 | 在 backend 本地安装/读取 |
| 文件面板 / 上传 / 下载 | 经沙箱网关 | 直接读 backend 本地目录 |
| `Read/Write/Edit/Glob/Grep/Bash` | 在沙箱内执行 | 在沙箱内执行（懒创建） |
| 打开会话/纯聊天 | 可能要等沙箱 | 不创建沙箱，立即返回 |

`hybrid` 的路径约定是**绝对路径同构**：

```text
backend 看到：/app/data/workspaces/<user_id>/<workspace_id>
沙箱看到：   /app/data/workspaces/<user_id>/<workspace_id>
```

backend 和沙箱是两台机器、两个文件系统。只有让它们指向同一份数据，
路径同构才成立。否则会出现：

- 文件面板看到的是 backend 本地空目录；
- Agent 在沙箱里生成的文件，用户在面板里看不到；
- 用户上传的文件，沙箱里的工具读不到；
- 技能硬链接/共享缓存失效，退化成每次经网关传输。

---

## 2. 方案对比

### A. NFS 共享目录（推荐，已实测）

```text
Windows / backend 机器                         192.168.1.85
┌─────────────────────────┐                   ┌──────────────────────────────┐
│ backend 容器             │  NFSv4.1          │ nfs-server                   │
│ /app/data/workspaces ────┼──────────────────►│ /home/asd/agent-platform-data│
│ /app/sandbox-cache  ─────┼──────────────────►│   ├─ workspaces              │
└─────────────────────────┘                   │   └─ sandbox-cache           │
                                              │            ▲                 │
                                              │            │ host bind       │
                                              │ 沙箱容器 /app/data/workspaces │
                                              └──────────────────────────────┘
```

- backend 通过 NFS 读写；
- 沙箱通过 Docker host bind 直接读写宿主机同一目录；
- 两边路径字符串一致，`hybrid` 不需要路径翻译；
- 性能接近本地磁盘（NFS 在内网、`sync` 导出）。

### B. SMB / CIFS

思路与 NFS 相同，只是把 backend 的 NFS 卷换成 CIFS 卷，并在远程把同一目录
以 host bind 挂给沙箱。注意：

- Docker Desktop 的 CIFS 卷需要 `username/password/uid/gid`，权限映射比 NFS 麻烦；
- SMB 对硬链接支持依服务器配置而定，技能共享可能退化；
- 不建议作为首选，除非环境里只有 SMB。

### C. backend 与沙箱同机

如果 backend 可以搬到 `192.168.1.85`，直接用本地命名卷：

```dotenv
SANDBOX_RUNTIME_MODE=hybrid
SANDBOX_MOUNT_MODE=pvc
SANDBOX_VOLUME_NAME=agent-platform-backend-data
SANDBOX_VOLUME_WORKSPACES_SUBPATH=workspaces
```

这是最简单的 hybrid 形态，不需要 NFS，也不会有跨机时钟/缓存问题。

### D. 不共享：`full`

```dotenv
SANDBOX_RUNTIME_MODE=full
SANDBOX_MOUNT_MODE=pvc
SANDBOX_VOLUME_NAME=agent-platform-backend-data
```

所有文件操作都在沙箱内完成。远程部署可以正常工作，只是文件面板的每次
浏览/上传/下载都要经过沙箱网关。

---

## 3. 方案 A：NFS 共享卷（`192.168.1.85` 实际步骤）

### 3.1 目标布局

```text
192.168.1.85（/home 分区 1.8T）
/home/asd/agent-platform-data/
├── workspaces/          # 导出给 backend，同时 host bind 给沙箱
└── sandbox-cache/       # npm/pip/uv 共享缓存
    └── users/<user_id>/
```

> 为什么放在 `/home/asd` 而不是 `/srv`：这台机器的根分区只有 16G（可用 3.2G），
> `/home` 有 1.8T。NFS 导出子目录不要求父目录对客户端可见。

### 3.2 前置检查

在 `192.168.1.85` 上：

```bash
# NFS 服务端
dpkg -l | grep nfs-kernel-server || sudo apt-get update && sudo apt-get install -y nfs-kernel-server
sudo systemctl enable --now nfs-server
sudo systemctl is-active nfs-server

# 磁盘
df -h /home

# 防火墙：只对内网放行 2049/tcp（NFSv4）与 111/tcp+udp（NFSv3 端口映射）
# 具体命令按发行版/防火墙工具调整；不要对公网开放。
```

在 backend 所在机器上先确认能访问 `2049`：

```bash
# Windows PowerShell / Git Bash 均可
Test-NetConnection 192.168.1.85 -Port 2049
# 或
nc -vz 192.168.1.85 2049
```

### 3.3 创建目录并迁移已有工作区

如果远程已经有 Docker 卷 `agent-platform-backend-data`（里面是
`workspaces/<user>/...`），把数据复制到 NFS 导出目录：

```bash
# 在 192.168.1.85 上执行
mkdir -p /home/asd/agent-platform-data/workspaces
mkdir -p /home/asd/agent-platform-data/sandbox-cache

# 注意：源卷里的 workspaces/ 是子目录，目标是 workspaces 目录本身，
# 所以复制的是 /from/workspaces/. 而不是 /from/.
docker run --rm \
  -v agent-platform-backend-data:/from \
  -v /home/asd/agent-platform-data/workspaces:/to \
  alpine sh -c 'cp -a /from/workspaces/. /to/'

# 缓存卷通常可以为空；如果已有数据也一起复制
docker run --rm \
  -v agent-platform-sandbox-cache:/from \
  -v /home/asd/agent-platform-data/sandbox-cache:/to \
  alpine sh -c 'cp -a /from/. /to/'

du -sh /home/asd/agent-platform-data/workspaces
find /home/asd/agent-platform-data/workspaces -maxdepth 1 -mindepth 1 -type d | wc -l
```

> 迁移时最好先停 backend，并杀掉所有沙箱，避免复制过程中有人写入。
> 原卷 `agent-platform-backend-data` 保留不删，作为回滚备份。

### 3.4 配置 NFS 导出

编辑 `/etc/exports`（需要 root）：

```exports
# agent-platform shared workspace/cache
/home/asd/agent-platform-data/workspaces 192.168.0.0/16(rw,sync,no_subtree_check,no_root_squash,insecure)
/home/asd/agent-platform-data/sandbox-cache 192.168.0.0/16(rw,sync,no_subtree_check,no_root_squash,insecure)
```

然后：

```bash
sudo exportfs -ra
sudo exportfs -v
# 预期看到两个导出，参数包含 rw、sync、insecure、no_root_squash
```

参数说明：

| 参数 | 为什么需要 |
| --- | --- |
| `rw` | backend 要写工作区 |
| `sync` | 写入立即落盘，避免沙箱读到旧数据 |
| `no_subtree_check` | 减少文件移动/重命名时的 NFS 校验问题 |
| `no_root_squash` | 容器内是 root；如果 squash 成 nobody，backend/沙箱写文件会权限失败 |
| `insecure` | Docker Desktop 的 NFS 客户端使用高位源端口；不加会 mount 失败 |

> 安全提示：NFS 本身没有强认证，只靠来源 IP。务必把导出限制在
> `192.168.0.0/16` 或更小的网段，并用防火墙限制 2049/111，不要暴露公网。

从 backend 机器先做一次独立验证（可选，但建议）：

```bash
# Git Bash 下如果 device 的 ":..." 被路径转换，加 MSYS_NO_PATHCONV=1
MSYS_NO_PATHCONV=1 docker volume create \
  --driver local \
  --opt type=nfs \
  --opt o=addr=192.168.1.85,rw,nfsvers=4.1 \
  --opt device=:/home/asd/agent-platform-data/workspaces \
  nfs-probe

MSYS_NO_PATHCONV=1 docker run --rm -v nfs-probe:/mnt alpine \
  sh -c 'ls /mnt | head; echo ok > /mnt/.nfs-probe && cat /mnt/.nfs-probe'

docker volume rm nfs-probe
```

### 3.5 为什么沙箱用 `host` 而不是 `pvc`

OpenSandbox 的 `pvc` 子路径挂载在 Docker 上最终使用的是
`/home/asd/software/docker/volumes/<volume>/_data/<subpath>`。
如果这个卷是用 `--opt type=none --opt device=... --opt o=bind` 创建的
bind 卷，`_data` 只是 Docker 建的空目录，并不是 bind 的源目录。
结果就是：

- backend 通过 `-v 卷名:/data` 能看到 NFS 数据；
- 沙箱通过 pvc subPath 却挂到了空的 `_data/workspaces/<user>`；
- 沙箱里 `from-backend.txt` 返回 404。

因此本方案让沙箱改用 **host bind**：

```toml
# 192.168.1.85 的 config.toml
[storage]
# 允许 bind mount 的宿主机路径前缀；留空在该版本等于不允许任何路径
allowed_host_paths = ["/home/asd/agent-platform-data"]
```

改完后重启 server：

```bash
cd /home/asd/agent-platform-sandbox
docker compose restart opensandbox-server
curl -sS http://192.168.1.85:8090/health
```

此时沙箱创建请求里的 `Host.path=/home/asd/agent-platform-data/workspaces/<user>`
会通过校验。backend 与沙箱的挂载路径仍然一致：

| 位置 | 实际路径 |
| --- | --- |
| backend（NFS） | `/app/data/workspaces/<user>/<space>` |
| 沙箱（host bind） | `/app/data/workspaces/<user>/<space>` |
| 远程宿主机（真实文件） | `/home/asd/agent-platform-data/workspaces/<user>/<space>` |

> 代码层面 `hybrid` 已支持 `host`：backend 的 `local_user_root` 作为沙箱
> `mount_path`，`SANDBOX_HOST_WORKSPACE_ROOT` 只作为远程 bind 源。
> 相关测试：`backend/tests/test_sandbox_hybrid.py::test_hybrid_supports_host_mount`。
>
> 切换 `pvc` <-> `host` 时，旧沙箱的 metadata 没有 `mount_mode`，不会被重新附加；
> 但旧容器可能仍在运行/暂停，建议切换前先 `purge` 对应 workspace，
> 或手工 `docker rm -f` 旧沙箱容器。

### 3.6 backend 挂 NFS

仓库根目录新增/使用 `docker-compose.nfs.yml`：

```yaml
services:
  backend:
    volumes: !override
      - backend_data:/app/data
      - backend_workspaces_nfs:/app/data/workspaces
      - sandbox_cache_nfs:/app/sandbox-cache

volumes:
  backend_workspaces_nfs:
    name: agent-platform-workspaces-nfs
    driver: local
    driver_opts:
      type: nfs
      o: "addr=${NFS_SERVER},rw,nfsvers=4.1"
      device: ":${NFS_WORKSPACES_EXPORT}"
  sandbox_cache_nfs:
    name: agent-platform-sandbox-cache-nfs
    driver: local
    driver_opts:
      type: nfs
      o: "addr=${NFS_SERVER},rw,nfsvers=4.1"
      device: ":${NFS_CACHE_EXPORT}"
```

> `!override` 用于替换 base compose 里的 `sandbox_cache:/app/sandbox-cache`，
> 避免同一挂载点重复。Docker Compose v2.24+ 支持；本仓库使用 v5.x。

### 3.7 `.env` 完整片段（实际值）

```dotenv
# ---- backend -> 远程 OpenSandbox ----
SANDBOX_BACKEND=opensandbox
SANDBOX_DOMAIN=192.168.1.85:8090
SANDBOX_PROTOCOL=http
SANDBOX_API_KEY=<与远程 config.toml 一致>
SANDBOX_IMAGE=agent-platform-sandbox:latest

# ---- hybrid：文件面板/技能本地，工具走沙箱 ----
SANDBOX_RUNTIME_MODE=hybrid
SANDBOX_ISOLATION=per_user

# ---- 沙箱用 host bind 挂远程宿主机目录 ----
SANDBOX_MOUNT_MODE=host
SANDBOX_HOST_WORKSPACE_ROOT=/home/asd/agent-platform-data/workspaces
SANDBOX_HOST_CACHE_ROOT=/home/asd/agent-platform-data/sandbox-cache/users

# host 模式忽略下面三个 pvc 变量；保留是为了切回 pvc 时不用重写
SANDBOX_VOLUME_NAME=agent-platform-backend-data-shared
SANDBOX_VOLUME_WORKSPACES_SUBPATH=workspaces
SANDBOX_CACHE_VOLUME_NAME=agent-platform-sandbox-cache-shared

# ---- backend 本地 NFS 卷 ----
NFS_SERVER=192.168.1.85
NFS_WORKSPACES_EXPORT=/home/asd/agent-platform-data/workspaces
NFS_CACHE_EXPORT=/home/asd/agent-platform-data/sandbox-cache
```

注意：

- `SANDBOX_HOST_WORKSPACE_ROOT` 是**沙箱服务器上的宿主机路径**，不是 backend 的
  `/app/data/workspaces`；
- `SANDBOX_HOST_CACHE_ROOT` 会被代码拼上 `/<user_id>`，所以填到 `users` 这一级；
- 沙箱缓存挂载到 `/root/.cache`，backend 的 NFS 缓存挂到 `/app/sandbox-cache`；
- `SANDBOX_VOLUME_*` 在 host 模式下不参与挂载。

### 3.8 启动

```bash
# 首次或改了 .env / compose 后
docker compose -f docker-compose.yml -f docker-compose.nfs.yml up -d --build backend

# 之后只重启
docker compose -f docker-compose.yml -f docker-compose.nfs.yml up -d --no-build backend
```

**必须始终带 `-f docker-compose.nfs.yml`**，否则 backend 会回到本地命名卷，
文件面板又看不到远程数据。

> 开机顺序：先启动 NFS 服务器（`systemctl enable --now nfs-server`），
> 再启动 backend。NFS 不可用时 Docker 挂载会失败，backend 容器起不来。

检查挂载：

```bash
docker inspect agent-platform-backend-1 \
  --format '{{range .Mounts}}{{.Type}} {{.Name}} -> {{.Destination}}{{"\n"}}{{end}}'
# 预期包含：
# volume agent-platform-workspaces-nfs -> /app/data/workspaces
# volume agent-platform-sandbox-cache-nfs -> /app/sandbox-cache

docker compose exec -T backend python - <<'PY'
import os
print("workspaces is mount:", os.path.ismount("/app/data/workspaces"))
print("cache is mount:", os.path.ismount("/app/sandbox-cache"))
PY
```

### 3.9 端到端验收

下面这段会验证四件事：hybrid 打开不建沙箱、backend 写的文件沙箱能读、
沙箱写的文件 backend 能读、路径完全一致。

```bash
docker compose -f docker-compose.yml -f docker-compose.nfs.yml exec -T backend python - <<'PY'
import asyncio, os
from agent_platform.app.config import Settings
from agent_platform.workspace.factory import build_workspace_manager

USER, WS = "e" * 32, "f" * 32

async def main():
    s = Settings()
    print("mode:", s.sandbox_runtime_mode, "mount:", s.sandbox_mount_mode)
    m = build_workspace_manager(s)
    w = await m.get_workspace(USER, "probe-agent", "probe-session", WS)
    try:
        print("sandbox after open:", w.sandbox_id)          # 应为 None
        path = os.path.join(w.workdir, "from-backend.txt")
        open(path, "w").write("backend\n")
        await w.ensure_sandbox()
        print("sandbox after ensure:", w.sandbox_id)
        backend = w._sandbox_workspace.get_backend()
        print("sandbox reads:", (await backend.read_file(path)).decode().strip())
        spath = os.path.join(w.workdir, "from-sandbox.txt")
        await backend.write_file(spath, b"sandbox\n")
        print("backend reads:", open(spath).read().strip())
        result = await backend.exec_shell(["sh", "-c", "pwd"])
        print("sandbox pwd:", result.stdout.decode().strip())
    finally:
        await m.purge(WS)

asyncio.run(main())
PY
```

预期输出：

```text
mode: hybrid mount: host
sandbox after open: None
sandbox after ensure: <uuid>
sandbox reads: backend
backend reads: sandbox
sandbox pwd: /app/data/workspaces/eeee.../ffff...
```

清理探针数据：

```bash
# 在 192.168.1.85 上，用 root 容器删除探针用户目录
docker run --rm -v /home/asd/agent-platform-data:/data alpine \
  sh -c 'rm -rf /data/workspaces/eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee \
                 /data/sandbox-cache/users/eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee'
```

> `purge` 只 kill 沙箱，不删除工作区文件；这是平台现有语义，见第 6 节。

---

## 4. 方案 B：SMB / CIFS（未实测，供参考）

如果 NFS 不可用，可以在 backend 的 compose override 里用 CIFS 卷：

```yaml
volumes:
  backend_workspaces_cifs:
    driver: local
    driver_opts:
      type: cifs
      o: "username=<user>,password=<pass>,uid=0,gid=0,vers=3.0,iocharset=utf8"
      device: "//192.168.1.85/agent-platform/workspaces"
```

远程同样需要把 SMB 共享目录以 host bind 挂给沙箱，并加入
`allowed_host_paths`。风险：

- Docker Desktop 的 CIFS 对 `mfsymlinks`、硬链接、文件锁支持不完整；
- 权限映射（uid/gid）不当会导致沙箱写文件失败；
- 技能安装的硬链接可能退化为复制，甚至失败；
- 性能通常低于 NFS。

除非环境只允许 SMB，否则优先 NFS。

---

## 5. 方案 C：backend 搬到沙箱服务器（最简单）

如果 backend 容器可以运行在 `192.168.1.85`：

```dotenv
SANDBOX_BACKEND=opensandbox
SANDBOX_DOMAIN=opensandbox-server:8090   # 同 compose 网络
SANDBOX_RUNTIME_MODE=hybrid
SANDBOX_MOUNT_MODE=pvc
SANDBOX_VOLUME_NAME=agent-platform-backend-data
SANDBOX_VOLUME_WORKSPACES_SUBPATH=workspaces
SANDBOX_CACHE_VOLUME_NAME=agent-platform-sandbox-cache
```

backend 与沙箱挂同一个命名卷，路径同构，不需要 NFS、不需要
`allowed_host_paths`。这是 hybrid 最稳的形态。

---

## 6. 数据迁移、删除与备份

### 6.1 从本地卷迁移到远程 NFS

```bash
# 本机：打包
docker run --rm \
  -v agent-platform-backend-data:/data \
  -v "$PWD/.tmp:/backup" \
  alpine tar czf /backup/workspaces.tgz -C /data workspaces

scp .tmp/workspaces.tgz asd@192.168.1.85:/home/asd/agent-platform-sandbox/

# 远程：解压到 NFS 导出目录
docker run --rm \
  -v /home/asd/agent-platform-sandbox:/backup \
  -v /home/asd/agent-platform-data/workspaces:/to \
  alpine sh -c 'rm -rf /tmp/workspaces \
                 && tar xzf /backup/workspaces.tgz -C /tmp \
                 && cp -a /tmp/workspaces/. /to/ \
                 && du -sh /to'
```

### 6.2 删除语义

- 删除空间/会话时，backend 会 `purge` 沙箱；
- **不会删除远程 NFS 目录里的 `workspaces/<user>/<space>`**；
- 需要严格的数据保留策略时，在远程增加定时清理任务，或扩展平台删除逻辑。

### 6.3 回滚

```bash
# 停掉 NFS 覆盖的 backend
docker compose stop backend

# 改回 full + 远程 pvc（或本地 local 后端）
# .env: SANDBOX_RUNTIME_MODE=full, SANDBOX_MOUNT_MODE=pvc
docker compose up -d --no-build backend
```

原远程卷 `agent-platform-backend-data` 仍在，可作为回滚数据源。

---

## 7. 排障

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| backend 启动后 `/app/data/workspaces` 为空 | 没带 `-f docker-compose.nfs.yml` | 带 override 重启；检查 `docker inspect` 的 Mounts |
| NFS 卷创建失败 `protocol not supported` | 服务器只开了 NFSv3 | 改 `nfsvers=3`，并放行 111/2049 |
| Docker Desktop mount 失败 | 源端口/防火墙 | 导出加 `insecure`；放行 2049 |
| 沙箱里文件 404 | 用了 pvc + bind 卷 | 改 `SANDBOX_MOUNT_MODE=host`，并配置 `allowed_host_paths` |
| `Host path ... is not under any allowed prefix` | server 没放行 | `[storage] allowed_host_paths` 加上 NFS 根目录并重启 server |
| 沙箱写文件 `Permission denied` | NFS squash/uid 映射 | 导出加 `no_root_squash`；或统一 uid/gid |
| 文件面板能看到，但沙箱看不到 | 沙箱 host 路径配错 | 检查 `SANDBOX_HOST_WORKSPACE_ROOT` 是否远程真实路径 |
| 文件已写入但短时间不可见 | NFS 属性缓存 | 等 1–3 秒；必要时给 backend NFS 卷加 `actimeo=1` 或 `lookupcache=none`（会降低性能） |
| 删除空间后文件还在 | 平台不清理远程目录 | 见 6.2，增加清理任务 |
| `!override` 报错 | Compose 版本过旧 | 升级 Compose ≥ 2.24，或手工把 base 的缓存挂载去掉 |
| 改了 NFS 路径后仍挂旧目录 | Docker 卷保留了旧的 `driver_opts` | `docker volume rm agent-platform-workspaces-nfs agent-platform-sandbox-cache-nfs` 后重新 `up`（先停 backend） |

排查顺序：

1. `docker inspect` 确认 backend 三个挂载点；
2. backend 内 `os.path.ismount` 是否为 True；
3. 在 backend 写文件，远程 `ls` 能否看到；
4. 创建沙箱后 `docker inspect <sandbox>` 看 `Mounts` 的 `Source` 是否为
   `/home/asd/agent-platform-data/...`；
5. `docker exec <sandbox> ls` 看挂载路径；
6. server 日志是否有 `HOST_PATH_NOT_ALLOWED`。

---

## 8. 安全清单

- [ ] NFS 只导出到内网网段（如 `192.168.0.0/16`），防火墙限制 2049/111；
- [ ] 不要把 `no_root_squash` 的导出暴露给不可信网络；
- [ ] `config.toml` 权限 600，`api_key` 不提交仓库；
- [ ] `allowed_host_paths` 只放工作区根目录，不要放 `/` 或 `/home`；
- [ ] 8090 / 40000-60000 只对 backend 所在机器开放；
- [ ] 定期备份 `/home/asd/agent-platform-data`；
- [ ] backend 的 NFS 卷只挂工作区/缓存，不要把整个 `/app/data` 放 NFS；
- [ ] 跨不可信网络时给 OpenSandbox server 加 TLS，并改 `SANDBOX_PROTOCOL=https`。

---

## 9. 示例文件

`docs/operations/examples/remote-sandbox-85/` 下是从 `192.168.1.85` 整理出的
可复制示例（API Key 已替换为占位符）：

| 文件 | 用途 |
| --- | --- |
| `opensandbox-config.toml.example` | server 配置，含 `[storage] allowed_host_paths` |
| `docker-compose.yml` | server 的 compose |
| `nfs-exports.example` | `/etc/exports` 内容 |
| `setup-nfs.sh` | 创建目录、迁移数据、导出 NFS 的脚本 |
| `README.md` | 文件对应关系与执行顺序 |
