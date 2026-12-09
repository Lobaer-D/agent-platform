# 远程 OpenSandbox 部署

> 记录时间：2026-12-09
> 场景：backend 仍在本机运行，沙箱执行迁移到内网服务器（192.168.1.85）
> 从零构建镜像、生成 API Key、逐项配置环境变量的完整教程见
> [sandbox-service-build-guide.md](sandbox-service-build-guide.md)。

## 1. 架构

```text
本机 Docker Desktop                         192.168.1.85（48 核 / 30 GB）
┌───────────────────────┐                   ┌────────────────────────────────────┐
│ backend 容器           │  HTTP + API Key   │ opensandbox-server（控制面）        │
│ SANDBOX_DOMAIN=        │ ────────────────► │   /home/asd/agent-platform-sandbox  │
│   192.168.1.85:8090    │                   │        │ /var/run/docker.sock       │
│                       │                   │        ▼                            │
│ 文件面板 / Agent 工具   │ ◄──────────────── │ 沙箱容器（execd 端口 40000-60000）   │
└───────────────────────┘   execd 数据面     └────────────────────────────────────┘
          │                                              ▲
          │ NFSv4.1                                      │ host bind
          ▼                                              │
   /home/asd/agent-platform-data/workspaces ─────────────┘
   （backend 挂到 /app/data/workspaces；沙箱挂到同一绝对路径）
```

要点：

- `opensandbox-server` 不是无状态代理，它必须运行在**沙箱容器所在的那台 Docker 宿主机**上，
  因为它要通过 `/var/run/docker.sock` 创建、暂停、销毁沙箱；
- backend 只连接 `opensandbox-server`，不直接操作远程 Docker；
- **当前实际部署**是 `hybrid` + NFS + host bind：
  - backend 用 `docker-compose.nfs.yml` 把远程 `/home/asd/agent-platform-data/workspaces`
    挂到 `/app/data/workspaces`；
  - 沙箱用 `SANDBOX_MOUNT_MODE=host` 直接 bind 远程宿主机
    `/home/asd/agent-platform-data/workspaces/<user>` 到同一绝对路径
    `/app/data/workspaces/<user>`；
  - 两边看到同一份文件，文件面板/技能在 backend 本地，工具在沙箱内执行。
- 如果不想配置 NFS，也可以退回 `SANDBOX_RUNTIME_MODE=full`：所有文件操作走沙箱网关，
  功能完整，只是每次浏览/上传/下载多一跳。
- 完整方案对比、NFS 创建步骤和环境变量见
  [sandbox-volume-sharing.md](sandbox-volume-sharing.md)；
  服务器示例文件见
  [examples/remote-sandbox-85/](examples/remote-sandbox-85/)。

## 2. 远程服务器部署

目录：`/home/asd/agent-platform-sandbox/`

```text
config.toml            # server 配置（含 API Key，权限 600）
docker-compose.yml     # opensandbox-server 服务
sandbox.Dockerfile     # 沙箱镜像构建文件
opensandbox_state      # compose 命名卷：server 的 SQLite 状态
```

`docker-compose.yml` 的关键点：

- 镜像：`sandbox-registry.cn-zhangjiakou.cr.aliyuncs.com/opensandbox/server:release-1.3.0`
- 挂载 `/var/run/docker.sock`（等同宿主 root，禁止把 8090 暴露到公网）
- 端口只绑定内网地址：`192.168.1.85:8090:8090`
- `restart: unless-stopped`

`config.toml` 的关键点：

| 配置 | 值 | 作用 |
| --- | --- | --- |
| `[server] api_key` | 随机 64 位十六进制 | backend 通过 `OPEN-SANDBOX-API-KEY` 认证 |
| `[server] eip` | `192.168.1.85` | 返回给客户端时使用的宿主 IP |
| `[docker] host_ip` | `192.168.1.85` | 桥接模式下沙箱端点地址 |
| `[docker] publish_host` | `192.168.1.85` | execd 端口只发布到内网地址 |
| `[docker] port_range_min/max` | `40000` / `60000` | 每个沙箱占用 2–3 个端口 |

API Key 生成：

```bash
openssl rand -hex 32
```

写入 `config.toml` 后执行 `chmod 600 config.toml`，然后：

```bash
cd /home/asd/agent-platform-sandbox
docker compose up -d
docker compose ps
docker compose logs -f
```

## 3. 沙箱镜像

镜像必须在**远程服务器的 Docker** 中存在（server 不会去拉取私有标签）：

```bash
# 在远程服务器上
cd /home/asd/agent-platform-sandbox
docker build -f sandbox.Dockerfile -t agent-platform-sandbox:latest .
```

镜像在 AgentScope gateway 预烘焙层之上，额外包含：

- 数据分析：`numpy`、`pandas`、`scipy`、`scikit-learn`、`statsmodels`、`sympy`
- 绘图：`matplotlib`、`seaborn`、`plotly`（`MPLCONFIGDIR=/root/.config/matplotlib`）
- 办公/文档：`openpyxl`、`xlsxwriter`、`xlrd`、`python-docx`、`python-pptx`、
  `pypdf`、`pdfplumber`
- Web/数据：`requests`、`httpx`、`beautifulsoup4`、`lxml`、`pyyaml`、`jinja2`
- 数据库：`sqlalchemy`、`pymysql`、`psycopg2-binary`、`redis`、`pymongo`
- 空间数据/插值：`shapely`、`pyproj`、`geopandas`、`pykrige`（克里金插值）
- 中文字体：`fonts-noto-cjk`（Noto Sans CJK SC）、`fonts-wqy-zenhei`

matplotlib 已默认使用 `Noto Sans CJK SC` 并关闭负号乱码，字体缓存预生成在镜像内。

## 4. backend 配置

根目录 `.env`（不要提交仓库）：

```dotenv
SANDBOX_BACKEND=opensandbox
SANDBOX_DOMAIN=192.168.1.85:8090
SANDBOX_PROTOCOL=http
SANDBOX_API_KEY=<与远程 config.toml 一致>
SANDBOX_IMAGE=agent-platform-sandbox:latest

# hybrid + NFS + host bind（当前实际部署）
SANDBOX_RUNTIME_MODE=hybrid
SANDBOX_MOUNT_MODE=host
SANDBOX_HOST_WORKSPACE_ROOT=/home/asd/agent-platform-data/workspaces
SANDBOX_HOST_CACHE_ROOT=/home/asd/agent-platform-data/sandbox-cache/users

# backend 本地 NFS 卷（docker-compose.nfs.yml 使用）
NFS_SERVER=192.168.1.85
NFS_WORKSPACES_EXPORT=/home/asd/agent-platform-data/workspaces
NFS_CACHE_EXPORT=/home/asd/agent-platform-data/sandbox-cache
```

远程 server 的 `config.toml` 还需要放行 host 挂载根目录：

```toml
[storage]
allowed_host_paths = ["/home/asd/agent-platform-data"]
```

重建 backend（必须带 NFS override）：

```bash
docker compose -f docker-compose.yml -f docker-compose.nfs.yml up -d --build backend
curl http://localhost:8000/health
```

> 不用 NFS 时，改回 `SANDBOX_RUNTIME_MODE=full` + `SANDBOX_MOUNT_MODE=pvc`，
> 直接 `docker compose up -d --no-build backend`。

## 5. 数据迁移

remote 的 NFS 目录与本地卷默认是两套数据。切换前把本地 `workspaces` 导入
NFS 导出目录（详见 [sandbox-volume-sharing.md](sandbox-volume-sharing.md)）：

```bash
# 本机
docker run --rm \
  -v agent-platform-backend-data:/data \
  -v "$PWD/.tmp:/backup" \
  alpine tar czf /backup/workspaces.tgz -C /data workspaces
scp .tmp/workspaces.tgz asd@192.168.1.85:/home/asd/agent-platform-sandbox/

# 远程（解压到 NFS 导出目录）
docker run --rm \
  -v /home/asd/agent-platform-sandbox:/backup \
  -v /home/asd/agent-platform-data/workspaces:/to \
  alpine sh -c 'rm -rf /tmp/workspaces \
                 && tar xzf /backup/workspaces.tgz -C /tmp \
                 && cp -a /tmp/workspaces/. /to/'
```

如果远程已经有 Docker 卷 `agent-platform-backend-data`，也可以直接：

```bash
docker run --rm \
  -v agent-platform-backend-data:/from \
  -v /home/asd/agent-platform-data/workspaces:/to \
  alpine sh -c 'cp -a /from/workspaces/. /to/'
```

沙箱共享缓存卷（npm/pip/uv）可以不迁移，缺失时会重新下载。

## 6. 验收

```bash
# 控制面健康（不需要 Key）
curl http://192.168.1.85:8090/health

# 认证与列表
KEY=$(grep '^SANDBOX_API_KEY=' .env | cut -d= -f2-)
curl -H "OPEN-SANDBOX-API-KEY: $KEY" http://192.168.1.85:8090/v1/sandboxes
```

hybrid + host + NFS 的完整往返（打开不建沙箱 → backend 写 → 沙箱读 →
沙箱写 → backend 读）：

```bash
docker compose -f docker-compose.yml -f docker-compose.nfs.yml exec -T backend python - <<'PY'
import asyncio, os
from agent_platform.app.config import Settings
from agent_platform.workspace.factory import build_workspace_manager

USER, WS = "e" * 32, "f" * 32

async def main():
    s = Settings()
    print("domain:", s.sandbox_domain)
    print("mode:", s.sandbox_runtime_mode, "mount:", s.sandbox_mount_mode)
    m = build_workspace_manager(s)
    w = await m.get_workspace(USER, "integration-agent", "integration-session", WS)
    try:
        print("sandbox after open:", w.sandbox_id)          # None
        path = os.path.join(w.workdir, "from-backend.txt")
        open(path, "w").write("backend\n")
        await w.ensure_sandbox()
        print("sandbox:", w.sandbox_id)
        b = w._sandbox_workspace.get_backend()
        print(await b.read_file(path))                      # b'backend\n'
        spath = os.path.join(w.workdir, "from-sandbox.txt")
        await b.write_file(spath, b"sandbox\n")
        print(open(spath).read())                           # sandbox
    finally:
        await m.purge(WS)

asyncio.run(main())
PY
```

> `full` 模式则直接用 `w.get_backend().write_file("/workspace/<ws>/...")`
> 经网关往返。两种模式都可以用，区别只是文件面板走本地还是沙箱。
> 探针结束后记得清理远程探针目录（见 volume-sharing 文档）。

## 7. 运维与注意事项

- 查看远程沙箱：`docker ps --filter name=sandbox-`，查看 server 日志：
  `cd ~/agent-platform-sandbox && docker compose logs -f`
- 更新镜像：重新 `docker build`，然后在 backend `.env` 更新
  `SANDBOX_IMAGE_DIGEST`（或设置 `SANDBOX_IMAGE_ROLLOUT=next_turn`）按策略重建旧沙箱。
- 回滚：`.env` 改回 `SANDBOX_RUNTIME_MODE=full` + `SANDBOX_MOUNT_MODE=pvc`，
  或 `SANDBOX_BACKEND=local`；然后 `docker compose up -d --no-build backend`。
- **必须带 NFS override**：backend 启动命令要包含
  `-f docker-compose.nfs.yml`，否则会挂本地空卷，文件面板看不到远程数据。
- **工作区删除不会清理远程目录**：backend 的 `shutil.rmtree` 只作用于本机目录，
  NFS 导出目录里的 `workspaces/<user>/<space>` 会保留。需要严格的数据保留策略时，
  应在远程增加清理任务，或在平台里扩展删除逻辑（当前未实现）。
- NFS 导出目录的 `_shared` 是每个用户所有临时会话的共享工作区，不要手工删除。
- NFS 导出只给内网网段；`no_root_squash` + `insecure` 是 Docker Desktop 场景
  的必需项，不要暴露公网。
- 远程 server 的 `[storage] allowed_host_paths` 必须包含
  `/home/asd/agent-platform-data`，否则沙箱创建报 `HOST_PATH_NOT_ALLOWED`。
- `opensandbox-server` 挂载 `docker.sock`，8090 与 40000-60000 端口只应开放给
  backend 所在机器；当前为内网 HTTP + API Key，未启用 TLS。
