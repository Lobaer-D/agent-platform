# 沙箱服务构建与部署详细教程

> 记录时间：2026-12-09
> 适用版本：OpenSandbox `release-1.3.0`、AgentScope `2.0.12`
> 目标：把 OpenSandbox 沙箱服务部署到一台独立的内网服务器，backend 留在本机或其他机器。
> 本文所有命令都以 Linux 沙箱服务器 + 本机 Docker Desktop 为例；
> 把 `<SANDBOX_HOST_IP>` 替换成沙箱服务器的内网 IP（当前环境为 `192.168.1.85`）。

---

## 0. 先弄清三个组件

| 组件 | 运行位置 | 作用 |
| --- | --- | --- |
| `backend` | 本机 / 应用服务器 | 平台主服务，调用 OpenSandbox API 创建沙箱 |
| `opensandbox-server` | **沙箱服务器** | 控制面：接收 API 请求，通过本机 Docker 创建/暂停/销毁沙箱 |
| 沙箱容器 | **沙箱服务器** | 真正执行 Bash / 文件读写的隔离容器，镜像为 `agent-platform-sandbox` |
| `execd` | 沙箱服务器（被 server 自动拉取） | 注入每个沙箱的数据面代理，提供命令和文件 API |

关系：

```text
backend ──HTTP + OPEN-SANDBOX-API-KEY──► opensandbox-server:8090
                                              │ /var/run/docker.sock
                                              ▼
                                         沙箱容器（agent-platform-sandbox）
                                              │ execd 端口 40000-60000
                                              ▼
                                        backend 直接访问数据面
```

关键结论：

- `opensandbox-server` 必须和沙箱容器在**同一台 Docker 宿主机**上，因为它要操作本机 Docker；
- backend 不需要能访问沙箱服务器的 Docker socket，只需要能访问 `8090` 和 `40000-60000`；
- 远程部署有两种可用形态：
  - **`full`**：backend 与沙箱不共享目录，文件面板/工具全部走沙箱网关；
  - **`hybrid` + 共享目录**：backend 通过 NFS 读写工作区，沙箱通过 host bind
    挂同一目录；文件面板/技能在 backend 本地，工具在沙箱内执行。
- `hybrid` + NFS 的完整步骤、方案对比和示例文件见
  [sandbox-volume-sharing.md](sandbox-volume-sharing.md) 与
  [examples/remote-sandbox-85/](examples/remote-sandbox-85/)。
- 不想配 NFS 时，`full` 仍然完全可用，不需要共享卷。

---

## 1. 前置条件

### 1.1 沙箱服务器

- Linux x86_64，Docker ≥ 24，Docker Compose v2（或直接用 `docker run`）；
- 当前用户能执行 `docker`（在 `docker` 组，或使用 root）；
- 建议 ≥ 8 核 / 16GB 内存；每个沙箱默认 1 CPU / 2GiB；
- 磁盘：沙箱镜像约 1.6GB，server 镜像约 300MB，工作区数据另算；
- 已放行：`8090`、`40000-60000`（至少对 backend 所在机器放行）。

检查：

```bash
docker --version
docker compose version
docker info --format '{{.DockerRootDir}} {{.NCPU}} {{.MemTotal}}'
df -h /var/lib/docker /home
```

> Docker 数据目录最好在大容量分区。本文示例把 Docker 数据放在 `/home/asd/software/docker`。

### 1.2 网络

在 backend 所在机器上确认能访问：

```bash
curl -sS -m 5 http://<SANDBOX_HOST_IP>:8090/health
# 预期：{"status":"healthy"}
```

如果这里不通，先解决路由/防火墙，不要继续。

### 1.3 代码仓库

在 backend 所在机器上，仓库根目录需要有：

```text
docker/sandbox.Dockerfile       # 沙箱镜像构建文件
docker-compose.yml              # 本机编排（backend 用）
.env                            # backend 环境变量（已 gitignore）
```

---

## 2. 第一步：在沙箱服务器上准备目录和配置

以下命令都在**沙箱服务器**执行。

```bash
mkdir -p ~/agent-platform-sandbox
cd ~/agent-platform-sandbox
```

最终目录：

```text
agent-platform-sandbox/
├── docker-compose.yml
├── config.toml            # 含 API Key，权限 600
├── sandbox.Dockerfile     # 从仓库复制过来
└── build.log              # 构建日志（临时文件）
```

### 2.1 生成 API Key

API Key 不是从某个平台申请的，而是**自己生成的一段随机字符串**，server 和 backend 各保存一份，
backend 每次请求时放在 `OPEN-SANDBOX-API-KEY` 请求头里。

```bash
openssl rand -hex 32
```

输出示例（只是示例，不要直接使用）：

```text
6f1c2d3e4b5a69788796a5b4c3d2e1f00112233445566778899aabbccddeeff0
```

（上面只是示例，请使用你自己生成的随机值。）

也可以用自己的密码生成器，要求：

- 长度建议 ≥ 32 字节（64 个十六进制字符）；
- 只放在 server 的 `config.toml` 和 backend 的 `.env` 里；
- 不要写进 git、聊天记录或截图。

> 如果暂时不想启用认证（只允许本机/完全可信的内网调试），可以把 `api_key` 留空，
> 并在 compose 里设置 `OPENSANDBOX_INSECURE_SERVER: "YES"`。
> **远程部署不要这样做**，server 挂载了 `docker.sock`，等于宿主 root。

### 2.2 编写 `config.toml`

```toml
# /home/asd/agent-platform-sandbox/config.toml
# 完整字段可以用 `opensandbox-server init-config` 生成；这里只保留远程部署需要的。

[server]
# 容器内监听地址；容器外由 compose 端口映射控制。
host = "0.0.0.0"
port = 8090

# 返回给客户端的宿主 IP。远程 backend 用它拼沙箱端点。
eip = "<SANDBOX_HOST_IP>"

# 必填（远程部署）。backend 请求头：OPEN-SANDBOX-API-KEY: <同一个值>
api_key = "<生成的 API Key>"

[proxy]
# server 在容器里，沙箱端口发布在宿主机；不要做 internal 解析。
resolve_internal = false

[runtime]
type = "docker"
# 每个沙箱注入的 execd 镜像；server 会自动拉取，建议提前 docker pull。
execd_image = "sandbox-registry.cn-zhangjiakou.cr.aliyuncs.com/opensandbox/execd:v1.1.0"

[store]
# server 的元数据（沙箱记录）持久化位置，容器内路径，挂到命名卷。
type = "sqlite"
path = "/root/.opensandbox/opensandbox.db"

[docker]
# 沙箱容器网络模式。
network_mode = "bridge"

# 桥接模式下，返回给客户端的沙箱端点使用这个宿主 IP。
# 在容器里不能用 host.docker.internal 给远程 backend 用。
host_ip = "<SANDBOX_HOST_IP>"

# Docker 发布沙箱端口时绑定的 HostIp。只绑内网地址，避免暴露到公网。
publish_host = "<SANDBOX_HOST_IP>"

# 每个沙箱需要 2-3 个端口；范围至少 100 个。
port_range_min = 40000
port_range_max = 60000

# 每个沙箱的进程数上限。
pids_limit = 4096

[storage]
# 允许沙箱 bind mount 的宿主机路径前缀。
# 只有 hybrid + host 方案需要；full + pvc 不需要。
# 该版本留空等于不允许任何 host path，报 HOST_PATH_NOT_ALLOWED。
allowed_host_paths = ["<SANDBOX_DATA_ROOT>"]

[ingress]
# 直接发布端口；需要网关模式时再改。
mode = "direct"
```

字段速查：

| 配置 | 必填 | 说明 |
| --- | --- | --- |
| `server.host` | 是 | 容器内监听，通常 `0.0.0.0` |
| `server.port` | 是 | 默认 `8090` |
| `server.eip` | 远程建议 | 返回端点时使用的宿主 IP |
| `server.api_key` | 远程必填 | 空值时 server 要求 `OPENSANDBOX_INSECURE_SERVER=YES` |
| `docker.host_ip` | 远程必填 | 桥接模式端点地址 |
| `docker.publish_host` | 建议 | 端口只发布到内网 IP |
| `docker.port_range_min/max` | 是 | 沙箱数据端口范围 |
| `runtime.execd_image` | 是 | execd 镜像地址 |
| `store.path` | 是 | SQLite 元数据路径 |
| `storage.allowed_host_paths` | hybrid+host 必填 | 允许 bind 的宿主机路径前缀，如 `/home/asd/agent-platform-data`；留空等于不允许 |

改好权限：

```bash
chmod 600 config.toml
ls -l config.toml   # -rw------- 
```

### 2.3 编写 `docker-compose.yml`

```yaml
# /home/asd/agent-platform-sandbox/docker-compose.yml
name: agent-platform-sandbox

services:
  opensandbox-server:
    image: sandbox-registry.cn-zhangjiakou.cr.aliyuncs.com/opensandbox/server:release-1.3.0
    container_name: opensandbox-server
    environment:
      SANDBOX_CONFIG_PATH: /etc/opensandbox/config.toml
      # 配了 api_key 就不要这个；只有无鉴权本地调试才需要。
      # OPENSANDBOX_INSECURE_SERVER: "YES"
    volumes:
      # 控制面通过它操作本机 Docker；等同宿主 root，务必限制 8090 的访问范围。
      - /var/run/docker.sock:/var/run/docker.sock
      # server 的 SQLite 状态，重建容器不丢沙箱记录。
      - opensandbox_state:/root/.opensandbox
      # 只读挂载配置。
      - ./config.toml:/etc/opensandbox/config.toml:ro
    ports:
      # 只绑定内网 IP。不要写 0.0.0.0:8090:8090。
      - "<SANDBOX_HOST_IP>:8090:8090"
    restart: unless-stopped

volumes:
  opensandbox_state:
```

先做一次 TOML 语法检查：

```bash
python3 -c "import tomllib; tomllib.load(open('config.toml','rb')); print('toml ok')"
```

> 配置字段的完整骨架可以在任意 server 容器里生成：
> `docker exec opensandbox-server opensandbox-server init-config /root/full.toml --force`
> 然后 `docker exec opensandbox-server cat /root/full.toml`。
> 字段是否被接受，以 `docker compose up -d` 后 server 日志和 `/health` 为准。

---

## 3. 第二步：准备镜像

远程部署一共涉及 3 个镜像：

| 镜像 | 来源 | 是否要自己构建 |
| --- | --- | --- |
| `opensandbox/server:release-1.3.0` | 阿里云 registry | 否，直接 pull |
| `opensandbox/execd:v1.1.0` | 阿里云 registry | 否，server 自动拉，建议预拉 |
| `agent-platform-sandbox:latest` | `docker/sandbox.Dockerfile` | **是，必须在沙箱服务器构建** |

### 3.1 拉取 server 和 execd

```bash
docker pull sandbox-registry.cn-zhangjiakou.cr.aliyuncs.com/opensandbox/server:release-1.3.0
docker pull sandbox-registry.cn-zhangjiakou.cr.aliyuncs.com/opensandbox/execd:v1.1.0
```

国内网络慢时，可以在能拉取的机器上 `docker save` 再传到沙箱服务器：

```bash
# 有外网的机器
docker save -o opensandbox-images.tar \
  sandbox-registry.cn-zhangjiakou.cr.aliyuncs.com/opensandbox/server:release-1.3.0 \
  sandbox-registry.cn-zhangjiakou.cr.aliyuncs.com/opensandbox/execd:v1.1.0

scp opensandbox-images.tar asd@<SANDBOX_HOST_IP>:/home/asd/

# 沙箱服务器
docker load -i /home/asd/opensandbox-images.tar
```

### 3.2 构建沙箱镜像 `agent-platform-sandbox`

#### 3.2.1 复制 Dockerfile

在 backend 所在仓库根目录：

```bash
scp docker/sandbox.Dockerfile asd@<SANDBOX_HOST_IP>:/home/asd/agent-platform-sandbox/
```

#### 3.2.2 Dockerfile 做了什么

镜像基于 `python:3.12-slim-bookworm`，分四层：

1. **系统与镜像源**
   - apt 换清华源，安装 `ca-certificates`、`curl`、`git`、`ripgrep`、`nodejs`、`npm`；
   - pip 全局源换清华 PyPI，安装 `uv`；
   - npm 源换 npmmirror；
   - 预装 `@amap/amap-maps-mcp-server@0.0.8`，提供 `mcp-amap` 命令。

2. **AgentScope gateway 预烘焙**
   - 把 `_mcp_gateway_app.py`、`_glob_helper.py` 和 gateway 用的 `.venv`
     预置到 `/root/.agentscope`；
   - 新沙箱启动时跳过 apt/uv/pip bootstrap，创建时间从约 40 秒降到约 10 秒；
   - `ARG AGENTSCOPE_VERSION` **必须与 `backend/uv.lock` 的 agentscope 版本一致**
     （当前 `2.0.12`），否则测试 `backend/tests/test_sandbox_image_version.py` 会失败。

3. **常用 Python 运行时**
   - 数据分析：`numpy pandas scipy scikit-learn statsmodels sympy`
   - 绘图：`matplotlib seaborn plotly`
   - 表格/文档：`openpyxl xlsxwriter xlrd python-docx python-pptx pypdf pdfplumber`
   - Web/数据：`requests httpx beautifulsoup4 lxml pyyaml jinja2 tabulate tqdm rich`
   - 数据库：`sqlalchemy pymysql psycopg2-binary redis pymongo`
   - 空间数据/插值：`shapely pyproj geopandas pykrige`
   - 其他：`pillow python-dateutil pytz`

4. **中文字体**
   - apt 安装 `fonts-noto-cjk`、`fonts-wqy-zenhei`；
   - `MPLCONFIGDIR=/root/.config/matplotlib`；
   - 默认 `matplotlibrc`：`font.sans-serif = Noto Sans CJK SC, WenQuanYi Zen Hei, DejaVu Sans`，
     `axes.unicode_minus = False`，`backend = Agg`；
   - 构建时已生成字体缓存，新建沙箱首次 `import matplotlib` 不用重新扫字体。

#### 3.2.3 构建

```bash
cd /home/asd/agent-platform-sandbox
docker build -f sandbox.Dockerfile -t agent-platform-sandbox:latest .
```

构建约 5–15 分钟，最终镜像约 1.6GB。

构建完成后验证：

```bash
# 版本与中文字体
docker run --rm agent-platform-sandbox:latest python -c "
import matplotlib, numpy, pandas, scipy, sklearn, geopandas, pykrige
import matplotlib.font_manager as fm
print(matplotlib.__version__, numpy.__version__, pandas.__version__)
print(sorted({f.name for f in fm.fontManager.ttflist if 'CJK' in f.name})[:5])
"

# 中文渲染
docker run --rm agent-platform-sandbox:latest python -c "
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
fig, ax = plt.subplots(); ax.set_title('中文测试：温度分布'); fig.savefig('/tmp/zh.png')
print('ok')
"

# 系统字体
docker run --rm agent-platform-sandbox:latest fc-list :lang=zh family | sort -u | head
```

#### 3.2.4 升级 agentscope 时

```bash
# 查 uv.lock 中的版本
grep -A2 'name = "agentscope"' backend/uv.lock | head -3

# 用相同版本重建
docker build \
  --build-arg AGENTSCOPE_VERSION=<版本> \
  -f sandbox.Dockerfile -t agent-platform-sandbox:latest .
```

同时同步修改 `docker/sandbox.Dockerfile` 里的 `ARG AGENTSCOPE_VERSION`。

#### 3.2.5 离线传输沙箱镜像

沙箱镜像很大，不建议频繁跨网传输；如果必须在别的机器构建后传到沙箱服务器：

```bash
# 构建机
docker save agent-platform-sandbox:latest | gzip > sandbox-image.tar.gz
scp sandbox-image.tar.gz asd@<SANDBOX_HOST_IP>:/home/asd/

# 沙箱服务器
gunzip -c /home/asd/sandbox-image.tar.gz | docker load
```

> 注意：镜像必须存在于 **opensandbox-server 所在机器的 Docker**。
> 只在 backend 机器上构建是没用的。

---

## 4. 第三步：启动 server 并验收

### 4.1 启动

```bash
cd /home/asd/agent-platform-sandbox
docker compose up -d
docker compose ps
docker compose logs -f
```

正常日志应显示 uvicorn 监听 `0.0.0.0:8090`，没有 API Key / insecure 相关报错。

### 4.2 健康检查与鉴权检查

在 backend 所在机器执行：

```bash
# 健康检查不需要 Key
curl -sS -m 5 http://<SANDBOX_HOST_IP>:8090/health
# {"status":"healthy"}

# 不带 Key：应返回 401
curl -sS -o /dev/null -w '%{http_code}\n' \
  http://<SANDBOX_HOST_IP>:8090/v1/sandboxes

# 带 Key：应返回 200 和空列表
KEY='<与 config.toml 一致的 API Key>'
curl -sS -H "OPEN-SANDBOX-API-KEY: $KEY" \
  http://<SANDBOX_HOST_IP>:8090/v1/sandboxes
# {"items":[],"pagination":{...}}
```

如果 401：

- 确认 header 名是 `OPEN-SANDBOX-API-KEY`（不是 `Authorization`）；
- 确认 `config.toml` 里的 `api_key` 与命令完全一致（不要有空格/换行）；
- 修改 `config.toml` 后需要 `docker compose restart`。

### 4.3 用 SDK 创建一次测试沙箱

在 backend 所在机器（有 `opensandbox` Python SDK 的环境，例如 `backend/.venv`）：

```python
import asyncio, datetime
from opensandbox import Sandbox
from opensandbox.config.connection import ConnectionConfig
from opensandbox.models.sandboxes import PVC, Volume
from opensandbox.models.execd import RunCommandOpts

HOST = "<SANDBOX_HOST_IP>:8090"
KEY = "<API Key>"

async def main():
    cfg = ConnectionConfig(
        protocol="http",
        domain=HOST,
        api_key=KEY,
        request_timeout=datetime.timedelta(seconds=180),
    )
    # 用独立探针卷，避免污染真实的 agent-platform-backend-data
    vol = Volume(
        name="ws",
        mount_path="/workspace",
        sub_path="workspaces/probe-user",
        pvc=PVC(claim_name="agent-platform-sandbox-probe"),
    )
    sb = await Sandbox.create(
        image="agent-platform-sandbox:latest",
        connection_config=cfg,
        volumes=[vol],
        timeout=datetime.timedelta(minutes=10),
        ready_timeout=datetime.timedelta(seconds=180),
        resource={"cpu": "2", "memory": "4Gi"},
    )
    print("created", sb.id)
    try:
        res = await sb.commands.run(
            "python -c \"import matplotlib,pandas,numpy;print('ok')\"",
            opts=RunCommandOpts(working_directory="/workspace"),
        )
        print("exit", res.exit_code)
        print([m.text for m in res.logs.stdout])
    finally:
        await sb.kill()

asyncio.run(main())
```

验证点：

- 能创建沙箱（说明 server、Docker、镜像正常）；
- 能执行命令（说明 `host_ip` / `publish_host` / 40000-60000 端口可达）；
- `/workspace` 能看到卷内容（说明 PVC 挂载正常）；
- 删除后 `docker ps` 里没有残留沙箱。

探针卷用完可以清理（在沙箱服务器执行）：

```bash
docker volume rm agent-platform-sandbox-probe
```

---

## 5. 第四步：配置 backend 环境变量

在 backend 所在仓库根目录编辑 `.env`（已 gitignore，不要提交）。

### 5.1 远程沙箱的最小配置

**形态一：不共享目录（`full`，最简单）**

```dotenv
SANDBOX_BACKEND=opensandbox
SANDBOX_DOMAIN=<SANDBOX_HOST_IP>:8090
SANDBOX_PROTOCOL=http
SANDBOX_API_KEY=<与 config.toml 一致>
SANDBOX_IMAGE=agent-platform-sandbox:latest

# 文件面板/技能/工具全部走沙箱网关
SANDBOX_RUNTIME_MODE=full

# 工作区/缓存使用远程 Docker 命名卷
SANDBOX_MOUNT_MODE=pvc
SANDBOX_VOLUME_NAME=agent-platform-backend-data
SANDBOX_VOLUME_WORKSPACES_SUBPATH=workspaces
SANDBOX_CACHE_VOLUME_NAME=agent-platform-sandbox-cache
```

```bash
docker compose up -d --no-build backend
curl -sS http://localhost:8000/health
```

**形态二：NFS 共享目录（`hybrid`，文件面板走本地）**

```dotenv
SANDBOX_BACKEND=opensandbox
SANDBOX_DOMAIN=<SANDBOX_HOST_IP>:8090
SANDBOX_PROTOCOL=http
SANDBOX_API_KEY=<与 config.toml 一致>
SANDBOX_IMAGE=agent-platform-sandbox:latest

SANDBOX_RUNTIME_MODE=hybrid
SANDBOX_MOUNT_MODE=host
SANDBOX_HOST_WORKSPACE_ROOT=/home/asd/agent-platform-data/workspaces
SANDBOX_HOST_CACHE_ROOT=/home/asd/agent-platform-data/sandbox-cache/users

NFS_SERVER=<SANDBOX_HOST_IP>
NFS_WORKSPACES_EXPORT=/home/asd/agent-platform-data/workspaces
NFS_CACHE_EXPORT=/home/asd/agent-platform-data/sandbox-cache
```

```bash
docker compose -f docker-compose.yml -f docker-compose.nfs.yml up -d --build backend
curl -sS http://localhost:8000/health
```

NFS 服务端、server 的 `allowed_host_paths`、数据迁移和验收见
[sandbox-volume-sharing.md](sandbox-volume-sharing.md)。

### 5.2 变量逐个说明

#### 连接与鉴权

| 变量 | 示例 | 说明 |
| --- | --- | --- |
| `SANDBOX_BACKEND` | `opensandbox` | `local` 表示在 backend 进程内执行；`opensandbox` 表示远程/容器沙箱 |
| `SANDBOX_DOMAIN` | `192.168.1.85:8090` | **server 地址**，不是沙箱地址；不要带 `http://` |
| `SANDBOX_PROTOCOL` | `http` | 有 TLS 终结时改 `https` |
| `SANDBOX_API_KEY` | 64 位十六进制 | 与 server `config.toml` 的 `api_key` 完全一致 |

#### 镜像与滚动

| 变量 | 默认/示例 | 说明 |
| --- | --- | --- |
| `SANDBOX_IMAGE` | `agent-platform-sandbox:latest` | 必须在 server 所在 Docker 中存在 |
| `SANDBOX_IMAGE_DIGEST` | 空 / 镜像 ID | 镜像内容变化时更新，配合 rollout |
| `SANDBOX_IMAGE_ROLLOUT` | `new_session` | `manual` 不自动重建；`new_session` 新会话绑定旧沙箱时重建；`next_turn` 下一轮重建 |

取镜像 ID：

```bash
docker inspect -f '{{.Id}}' agent-platform-sandbox:latest   # 在沙箱服务器执行
```

#### 挂载与工作区

| 变量 | `full` + pvc | `hybrid` + NFS | 说明 |
| --- | --- | --- | --- |
| `SANDBOX_MOUNT_MODE` | `pvc` | `host` | `host` 需要 server 配置 `[storage] allowed_host_paths` |
| `SANDBOX_VOLUME_NAME` | `agent-platform-backend-data` | 忽略 | 必须符合 DNS-1123（小写/数字/连字符，不能有下划线） |
| `SANDBOX_VOLUME_WORKSPACES_SUBPATH` | `workspaces` | 忽略 | 必须与 backend 的 `WORKSPACE_DIR` 相对 `DATA_DIR` 一致 |
| `SANDBOX_HOST_WORKSPACE_ROOT` | 空 | `/home/asd/agent-platform-data/workspaces` | 沙箱服务器上的宿主机路径，不是 backend 的 `/app/data/...` |
| `SANDBOX_HOST_CACHE_ROOT` | 空 | `/home/asd/agent-platform-data/sandbox-cache/users` | 代码会再拼 `/<user_id>` |
| `SANDBOX_CACHE_VOLUME_NAME` | `agent-platform-sandbox-cache` | 忽略 | npm/pip/uv 共享缓存卷，DNS-1123 |
| `SANDBOX_CACHE_SUBPATH` | `users` | 忽略 | 缓存卷内按用户隔离的子目录前缀 |
| `SANDBOX_CACHE_MOUNT_PATH` | `/root/.cache` | `/root/.cache` | 沙箱内缓存挂载点 |
| `SANDBOX_CACHE_DIR` | `/app/sandbox-cache` | `/app/sandbox-cache` | compose 中 backend 看到缓存卷的路径 |
| `NFS_SERVER` | 空 | `<SANDBOX_HOST_IP>` | 仅 `docker-compose.nfs.yml` 使用 |
| `NFS_WORKSPACES_EXPORT` | 空 | `/home/asd/agent-platform-data/workspaces` | 同上 |
| `NFS_CACHE_EXPORT` | 空 | `/home/asd/agent-platform-data/sandbox-cache` | 同上 |

> `full` + pvc 模式下，backend 本地也会执行 `os.makedirs`，但那只影响本机空目录；
> 远程卷上的 `workspaces/<user>` 和 `users/<user>` 子目录由 OpenSandbox server 自动创建。
>
> `hybrid` + host 模式下，backend 通过 NFS 看到同一份目录，`os.makedirs` 会真正
> 创建远程 NFS 目录；沙箱 host bind 的源路径必须已存在。

#### 生命周期与隔离

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `SANDBOX_TIMEOUT_SECONDS` | `1800` | 就绪/连接/恢复超时，不是寿命 |
| `SANDBOX_LIFETIME_SECONDS` | `86400` | server 端最大寿命，必须大于 TTL |
| `SANDBOX_LAZY_CREATE` | `true` | 第一次真实沙箱操作时才创建 |
| `SANDBOX_RUNTIME_MODE` | `full` | `full` 不需要共享目录；`hybrid` 需要 backend 与沙箱看到同一份工作区（同机 pvc / 跨机 NFS + host） |
| `SANDBOX_ISOLATION` | `per_user` | 同一用户临时会话共用一个 `_shared` 沙箱/工作区 |
| `SANDBOX_PREWARM_ENABLED` | `true` | `per_user` 模式下建会话后后台预热 |
| `SANDBOX_TTL` | `3600` | 空闲多久后 pause |
| `SANDBOX_MAX_RUNNING_PER_USER` | `0` | 0 表示不限 |
| `SANDBOX_MAX_RUNNING_GLOBAL` | `0` | 0 表示不限 |
| `SANDBOX_CREATE_MAX_CONCURRENCY` | `4` | 同时创建沙箱的上限 |

#### 其他

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `SANDBOX_GATEWAY_PORT` | `5600` | 沙箱内 MCP gateway 端口 |
| `SANDBOX_REQUEST_TIMEOUT_SECONDS` | `600` | SDK 请求超时 |
| `SANDBOX_RESOURCE_CPU` | 空 | 如 `2`，留空用 OpenSandbox 默认 |
| `SANDBOX_RESOURCE_MEMORY` | 空 | 如 `4Gi`，留空用默认 |
| `SANDBOX_NETWORK_DEFAULT_ACTION` | 空 | 出站策略 `allow`/`deny` |
| `SANDBOX_NETWORK_ALLOW` | 空 | 允许的域名/CIDR，逗号分隔 |
| `SANDBOX_SERVER_PORT` | `8090` | 只影响本机 compose 的端口映射，远程 backend 不用 |
| `SANDBOX_REAPER_*` | 见 `.env.example` | 本机工作区/孤儿沙箱回收，不扫描远程卷 |

### 5.3 `full` 与 `hybrid` 怎么选

`hybrid` 的设计是：

- MCP/技能在 backend 本地加载；
- 文件面板读 backend 本地工作区；
- 沙箱只执行 shell/文件工具，并且要求 backend 与沙箱看到
  **同一份目录、同一绝对路径**。

远程部署时，如果两者不共享目录，会出现：

- 文件面板看到的是 backend 本机空目录；
- Agent 在远程沙箱里生成的文件，用户在面板里看不到；
- 上传/下载路径与工具执行路径不一致。

所以：

| 条件 | 选择 |
| --- | --- |
| 没配 NFS/SMB，或不想增加存储依赖 | `full` + `pvc`：所有文件操作走沙箱网关 |
| 已按本文档配好 NFS，且 `allowed_host_paths` 放行 | `hybrid` + `host`：文件面板/技能本地，工具走沙箱 |
| backend 能搬到沙箱宿主机 | `hybrid` + `pvc`：backend 与沙箱挂同一个命名卷，最简单 |

> 关键不是 `hybrid` 本身，而是“backend 和沙箱是否看到同一份目录”。
> 共享目录方案见 [sandbox-volume-sharing.md](sandbox-volume-sharing.md)。

---

## 6. 第五步：迁移已有工作区（可选）

如果之前用本地沙箱，用户文件在本机命名卷 `agent-platform-backend-data` 里；
切换到远程 NFS 后，导出目录默认是空的。迁移步骤：

```bash
# 本机（backend 所在仓库根目录）
docker run --rm \
  -v agent-platform-backend-data:/data \
  -v "$PWD/.tmp:/backup" \
  alpine tar czf /backup/workspaces.tgz -C /data workspaces

scp .tmp/workspaces.tgz asd@<SANDBOX_HOST_IP>:/home/asd/agent-platform-sandbox/

# 沙箱服务器：解压到 NFS 导出目录
docker run --rm \
  -v /home/asd/agent-platform-sandbox:/backup \
  -v /home/asd/agent-platform-data/workspaces:/to \
  alpine sh -c 'rm -rf /tmp/workspaces \
                 && tar xzf /backup/workspaces.tgz -C /tmp \
                 && cp -a /tmp/workspaces/. /to/ \
                 && du -sh /to'
```

如果远程已经有 Docker 卷 `agent-platform-backend-data`（例如之前用 full+pvc），
也可以直接复制到 NFS 目录：

```bash
docker run --rm \
  -v agent-platform-backend-data:/from \
  -v /home/asd/agent-platform-data/workspaces:/to \
  alpine sh -c 'cp -a /from/workspaces/. /to/'
```

说明：

- 只迁移 `workspaces/` 即可；`preset-skills/`、`market-skills/` 留在本机 backend 数据卷；
- 缓存卷 `agent-platform-sandbox-cache` 可以不迁移，缺失时会重新下载；
- 迁移前最好暂停 backend 并 kill 所有沙箱，避免写入竞争；
- 旧的本机卷/远程卷**保留**，确认远程一切正常后再决定是否删除。

---

## 7. 第六步：端到端验收

### 7.1 从 backend 容器验证

**`full` + pvc：**

```bash
cd <仓库根目录>
docker compose exec -T backend python - <<'PY'
import asyncio
from agent_platform.app.config import Settings
from agent_platform.workspace.factory import build_workspace_manager

async def main():
    s = Settings()
    print("domain:", s.sandbox_domain)
    print("mode:", s.sandbox_runtime_mode, "mount:", s.sandbox_mount_mode)
    print("api_key_set:", bool(s.sandbox_api_key))
    m = build_workspace_manager(s)
    uid, wid = "d" * 32, "b" * 32
    try:
        w = await m.get_workspace(uid, "integration-agent", "integration-session", wid)
        b = w.get_backend()
        path = f"/workspace/{wid}/roundtrip.txt"
        await b.write_file(path, b"from-remote-sandbox")
        data = await b.read_file(path)
        print("ROUNDTRIP:", data)
        assert data == b"from-remote-sandbox"
    finally:
        await m.purge(wid)

asyncio.run(main())
PY
```

预期：

```text
domain: 192.168.1.85:8090
mode: full mount: pvc
api_key_set: True
ROUNDTRIP: b'from-remote-sandbox'
```

**`hybrid` + NFS + host：**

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
    w = await m.get_workspace(USER, "integration-agent", "integration-session", WS)
    try:
        print("sandbox after open:", w.sandbox_id)          # None
        path = os.path.join(w.workdir, "from-backend.txt")
        open(path, "w").write("backend\n")
        await w.ensure_sandbox()
        print("sandbox:", w.sandbox_id)
        b = w._sandbox_workspace.get_backend()
        print("sandbox reads:", (await b.read_file(path)).decode().strip())
        spath = os.path.join(w.workdir, "from-sandbox.txt")
        await b.write_file(spath, b"sandbox\n")
        print("backend reads:", open(spath).read().strip())
    finally:
        await m.purge(WS)

asyncio.run(main())
PY
```

预期：`sandbox after open: None`，随后能读到 `backend`，并能从 backend 读到
`sandbox`；沙箱内 `pwd` 与 backend 的 `w.workdir` 完全一致。

### 7.2 从平台页面验证

1. 打开用户端 → 新建/打开一个会话；
2. 发送一条消息，让 Agent 执行一个简单工具（如“列出当前目录”）；
3. 在沙箱服务器确认出现容器：

```bash
docker ps --filter name=sandbox- --format \
  '{{.Names}}\t{{.Status}}\t{{.Ports}}'
```

4. 打开文件抽屉，能浏览、上传、下载文件；
5. 删除空间会 kill 对应沙箱；删除临时会话时，`per_user` 模式下多个会话共用
   `_shared` 沙箱，只会 pause 而不是 kill（其它会话可能还在用）。确认方式：
   `docker ps -a --filter name=sandbox- --format '{{.Names}}\t{{.Status}}'`。

> 注意：删除空间/会话会 kill/pause 远程沙箱，但**不会删除远程卷里的工作区目录**。
> 需要严格数据保留策略时，另行增加远程清理任务。

---

## 8. 第七步：更新、轮换与运维

### 8.1 更新沙箱镜像

```bash
# 沙箱服务器
cd /home/asd/agent-platform-sandbox
docker build -f sandbox.Dockerfile -t agent-platform-sandbox:latest .

# 取新镜像 ID
docker inspect -f '{{.Id}}' agent-platform-sandbox:latest
```

在 backend `.env` 更新 `SANDBOX_IMAGE_DIGEST`（或设置 `SANDBOX_IMAGE_ROLLOUT=next_turn`），
然后重建 backend：

```bash
docker compose up -d --no-build backend
```

- `new_session`：新会话绑定到旧沙箱时重建；
- `next_turn`：下一次访问即使缓存命中也在下一轮重建；
- `manual`：不自动重建，需手工清理旧沙箱。

### 8.2 轮换 API Key

```bash
# 沙箱服务器
NEW_KEY=$(openssl rand -hex 32)
sed -i "s/^api_key = .*/api_key = \"$NEW_KEY\"/" ~/agent-platform-sandbox/config.toml
docker compose -f ~/agent-platform-sandbox/docker-compose.yml up -d
```

然后在本机 `.env` 更新 `SANDBOX_API_KEY`，重建 backend：

```bash
docker compose up -d --no-build backend
```

轮换期间旧 Key 立即失效，正在创建的沙箱请求会失败；建议在低峰期操作。

### 8.3 查看当前 Key

本机：

```bash
grep '^SANDBOX_API_KEY=' .env | cut -d= -f2-
```

沙箱服务器：

```bash
grep '^api_key' /home/asd/agent-platform-sandbox/config.toml
```

不要把输出发到公开渠道。

### 8.4 常用运维命令

```bash
# 沙箱服务器
cd /home/asd/agent-platform-sandbox
docker compose ps
docker compose logs -f --tail=100
docker ps --filter name=sandbox- --format '{{.Names}}\t{{.Status}}'
docker volume ls | grep -E 'agent-platform|opensandbox'
du -sh /home/asd/software/docker/volumes/agent-platform-backend-data 2>/dev/null

# 本机
docker compose logs -f backend
curl -sS http://localhost:8000/health
```

### 8.5 回滚到本地执行

1. 在本机 `.env` 设置：

```dotenv
SANDBOX_BACKEND=local
```

2. 重建 backend：

```bash
docker compose up -d --no-build backend
```

3. 如需恢复本地 OpenSandbox server：

```bash
docker compose --profile sandbox up -d --no-build
```

本机 `agent-platform-backend-data` 卷中的数据没有被删除，可以直接回滚。

---

## 9. 常见问题排查

| 现象 | 可能原因 | 处理 |
| --- | --- | --- |
| `401 Unauthorized` | Key 不一致 / header 名错 | 确认 `OPEN-SANDBOX-API-KEY` 与 `config.toml` 一致 |
| 启动时提示 insecure server | `api_key` 为空 | 填 `api_key`，或仅本地调试时设 `OPENSANDBOX_INSECURE_SERVER=YES` |
| `Connection refused` | 8090 未监听/防火墙/绑定错 | `ss -ltnp \| grep 8090`，确认 compose 绑定 `<SANDBOX_HOST_IP>:8090` |
| `SandboxReadyTimeoutException` | 沙箱端点不可达 | 检查 `host_ip`、`publish_host`、`eip` 是否为服务器内网 IP；检查 40000-60000 防火墙 |
| `image not found` | 镜像没在 server 所在 Docker | 在沙箱服务器 `docker build` 或 `docker load` |
| `422 claimName ... pattern` | 卷名含下划线/大写 | 用 `agent-platform-backend-data` |
| `subpath ... no such file` | 卷子目录不存在 | 新版本 server 会自动创建；旧版本先手工 `mkdir` |
| 沙箱能建但命令超时 | execd 端口被拦 | 放行 40000-60000，或缩小 `port_range` 并对齐防火墙 |
| 文件面板为空 | `hybrid` 但没共享目录，或没带 NFS override | 改 `full`，或按 [volume-sharing](sandbox-volume-sharing.md) 配 NFS 并带 `-f docker-compose.nfs.yml` |
| `HOST_PATH_NOT_ALLOWED` | server 没放行 host 路径 | `config.toml` 的 `[storage] allowed_host_paths` 加入工作区根目录，重启 server |
| 沙箱里文件 404，但 backend 能看到 | 用了 pvc + bind 卷 | 改 `SANDBOX_MOUNT_MODE=host`，让沙箱 bind 远程宿主机目录 |
| NFS mount 失败 `protocol not supported` | 服务器只开 NFSv3 | 改 `nfsvers=3`，放行 111/2049 |
| NFS mount 失败 `permission denied` | 导出未加 `insecure`/网段不对 | 检查 `/etc/exports` 与 `exportfs -v` |
| 中文乱码 | 镜像没装字体/没设字体 | 确认镜像包含 `fonts-noto-cjk`，`fc-list :lang=zh` 有输出 |
| agentscope 版本测试失败 | Dockerfile ARG 与 uv.lock 不一致 | 同步 `AGENTSCOPE_VERSION` 后重建 |
| 磁盘满 | 镜像/工作区增长 | 清理旧镜像/卷；Docker Root 放到大分区 |

排查顺序：

1. `curl /health` 是否 200；
2. 带 Key 的 `/v1/sandboxes` 是否 200；
3. server 日志有没有创建错误；
4. `docker ps` 有没有沙箱容器；
5. backend 能否访问沙箱容器发布在 `<SANDBOX_HOST_IP>:<port>` 的端口；
6. backend 日志里的 `SandboxReadyTimeoutException` / `ConnectionError`。

---

## 10. 安全清单

- [ ] `config.toml` 权限 600，不提交仓库；
- [ ] `api_key` 足够长（≥ 32 字节），server 与 backend 一致；
- [ ] `8090` 只对 backend 所在机器/内网开放，不暴露公网；
- [ ] `40000-60000` 只对内网开放；
- [ ] 使用 NFS 时，导出只给内网网段，防火墙限制 2049/111；
- [ ] `allowed_host_paths` 只放工作区根目录，不要放 `/` 或 `/home`；
- [ ] 不要在生产使用 `OPENSANDBOX_INSECURE_SERVER=YES`；
- [ ] 定期轮换 API Key；
- [ ] 明白 `opensandbox-server` 挂载 `docker.sock` 等于宿主 root；
- [ ] 远程工作区删除不会清理远程卷，按需增加保留/清理策略；
- [ ] 当前为内网 HTTP；跨不可信网络时应在 server 前加 TLS 反向代理，
      并让 backend 信任对应 CA（`SANDBOX_PROTOCOL=https`）。

---

## 11. 一页速查

```bash
# 沙箱服务器
mkdir -p ~/agent-platform-sandbox && cd ~/agent-platform-sandbox
# 1) config.toml：api_key / eip / host_ip / publish_host / port_range
# 2) docker-compose.yml：docker.sock + config.toml + 8090
# 3) sandbox.Dockerfile
docker pull sandbox-registry.cn-zhangjiakou.cr.aliyuncs.com/opensandbox/server:release-1.3.0
docker pull sandbox-registry.cn-zhangjiakou.cr.aliyuncs.com/opensandbox/execd:v1.1.0
docker build -f sandbox.Dockerfile -t agent-platform-sandbox:latest .
docker compose up -d

# 本机：形态一 full + pvc
# .env：
#   SANDBOX_BACKEND=opensandbox
#   SANDBOX_DOMAIN=<IP>:8090
#   SANDBOX_PROTOCOL=http
#   SANDBOX_API_KEY=<同上>
#   SANDBOX_IMAGE=agent-platform-sandbox:latest
#   SANDBOX_RUNTIME_MODE=full
#   SANDBOX_MOUNT_MODE=pvc
#   SANDBOX_VOLUME_NAME=agent-platform-backend-data
#   SANDBOX_VOLUME_WORKSPACES_SUBPATH=workspaces
docker compose up -d --no-build backend
curl -sS http://localhost:8000/health

# 本机：形态二 hybrid + NFS + host
# .env：
#   SANDBOX_RUNTIME_MODE=hybrid
#   SANDBOX_MOUNT_MODE=host
#   SANDBOX_HOST_WORKSPACE_ROOT=/home/asd/agent-platform-data/workspaces
#   SANDBOX_HOST_CACHE_ROOT=/home/asd/agent-platform-data/sandbox-cache/users
#   NFS_SERVER=<IP>
#   NFS_WORKSPACES_EXPORT=/home/asd/agent-platform-data/workspaces
#   NFS_CACHE_EXPORT=/home/asd/agent-platform-data/sandbox-cache
# server config.toml：
#   [storage]
#   allowed_host_paths = ["/home/asd/agent-platform-data"]
docker compose -f docker-compose.yml -f docker-compose.nfs.yml up -d --build backend
curl -sS http://localhost:8000/health

# 验收
curl -sS http://<IP>:8090/health
curl -sS -H "OPEN-SANDBOX-API-KEY: <KEY>" http://<IP>:8090/v1/sandboxes
```

NFS 目录创建、数据迁移、`/etc/exports` 与示例文件见
[sandbox-volume-sharing.md](sandbox-volume-sharing.md)。
