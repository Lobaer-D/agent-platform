<div align="center">

<img src="docs/assets/brand/robo-wordmark-transparent.svg" alt="RoBo" height="76" />

### 有想法？萝卜一下。

一句话的事，剩下的交给它。

<sub>**Just RoBo it.**</sub>

<p>
  <img src="docs/assets/brand/mascot/svg/robo-mascot-idle.svg" alt="小卜·待机" width="48" height="54" />
  <img src="docs/assets/brand/mascot/svg/robo-mascot-wave.svg" alt="小卜·招手" width="48" height="54" />
  <img src="docs/assets/brand/mascot/svg/robo-mascot-happy.svg" alt="小卜·开心" width="48" height="54" />
</p>

<img src="docs/assets/brand/robo-hero.png" alt="RoBo 官网首屏" width="100%" />

</div>

---

# RoBo

RoBo 是基于 AgentScope 2.0 的企业内部智能体平台骨架。

从零部署、管理端配置、用户指南与运维排障，见
[docs/使用说明.md](docs/使用说明.md)。

后端 HTTP API 的完整参考（认证、会话、聊天、工作区、知识库、管理端接口与 SSE 事件），见
[docs/后端API文档.md](docs/后端API文档.md)。

## 品牌

| 项 | 内容 |
| --- | --- |
| 项目 / 智能体名称 | **RoBo** |
| 中文 slogan | 有想法？萝卜一下。 |
| 英文 slogan | Just RoBo it |
| 品牌色 | 珊瑚红 `#FF5C46`（深色界面用 `#FF6A56`） |
| 图标 | 萝卜造型的 R 字标，见 `docs/assets/brand/` |
| 吉祥物 | 像素小卜（16 × 18 网格，14 个动作，透明背景） |

品牌文案（用户端已接入）：

| 场景 | 文案 |
| --- | --- |
| 加载中 | 正在萝卜… |
| 空状态 | 还没想法？先萝卜一个。 |
| 任务完成 | 萝卜好了。 |
| 报错 | 这个萝卜卡住了，再一下？ |
| 首次引导 | 萝卜一下，剩下的交给它。 |

### 小卜

像素吉祥物「小卜」：16 × 18 网格，珊瑚色身体、深描边、亮绿叶。录屏、品牌页和文档里都能见到它。

| 待机 | 看左 | 走路 | 跳跃 | 开心 | 睡觉 |
| :---: | :---: | :---: | :---: | :---: | :---: |
| <img src="docs/assets/brand/mascot/svg/robo-mascot-idle.svg" alt="小卜·待机" width="64" height="72" /> | <img src="docs/assets/brand/mascot/svg/robo-mascot-look-left.svg" alt="小卜·看左" width="64" height="72" /> | <img src="docs/assets/brand/mascot/svg/robo-mascot-walk-a.svg" alt="小卜·走路" width="64" height="72" /> | <img src="docs/assets/brand/mascot/svg/robo-mascot-jump.svg" alt="小卜·跳跃" width="64" height="72" /> | <img src="docs/assets/brand/mascot/svg/robo-mascot-happy.svg" alt="小卜·开心" width="64" height="72" /> | <img src="docs/assets/brand/mascot/svg/robo-mascot-sleep.svg" alt="小卜·睡觉" width="64" height="72" /> |

共 14 个动作：站立、眨眼、看左 / 右 / 上 / 下、惊讶、开心、招手、走路两帧、跳跃、坐下、睡觉。PNG 为 256 × 288 透明背景，SVG 可无损缩放。

- 素材：[`docs/assets/brand/mascot/`](docs/assets/brand/mascot/)
- 动作总表：[`robo-mascot-sheet.png`](docs/assets/brand/mascot/robo-mascot-sheet.png)
- 动效预览：[`preview.html`](docs/assets/brand/mascot/preview.html)

素材位置：

- `docs/assets/brand/`：README 与文档用图（字标、图标、首屏效果图）
- `docs/assets/brand/mascot/`：像素吉祥物「小卜」的 14 个动作（透明 PNG + SVG）
- `user-web/public/brand/`：用户端图标与字标（SVG + 多尺寸 PNG）
- `admin-web/public/brand/`：管理端图标与字标

## 架构

<img src="docs/assets/architecture/robo-architecture.png" alt="RoBo 平台架构" width="100%" />

管理端与用户端经 nginx **同源反向代理**访问 FastAPI 后端；后端复用 AgentScope 2.0 运行时，读写 PostgreSQL / Redis / Qdrant，并按需接入 OpenSandbox 沙箱与外部模型服务。

- 交互式 HTML 版本：[`docs/assets/architecture/robo-architecture.html`](docs/assets/architecture/robo-architecture.html)
- 图中未展开的可选组件：Langfuse（OTel 链路追踪）、OpenSandbox 的具体容器编排

## 组成

- `backend/`：FastAPI 主应用，复用 `agentscope.app.create_app()`，提供 JWT 认证、用户/分配/统计/审计 API
- `admin-web/`：管理端（React + Ant Design），开发端口 5174
- `user-web/`：用户端（改造自 AgentScope web_ui），开发端口 5173
- `docker/`：后端与两个前端的 Dockerfile、nginx 配置
- `scripts/`：一键构建 / 启动 / 停止 / 查看日志的 bash 脚本
- `agentscope-main/`：可选的 AgentScope 本地源码，仅作参考；后端依赖从 PyPI 安装（`agentscope>=2.0.12,<2.1`），不纳入 git

## 环境要求

- Docker ≥ 24 与 Docker Compose v2（一键部署方式）
- 本地开发另需：Python ≥ 3.11、uv、Node ≥ 20、pnpm

## 方式一：Docker 一键部署（推荐）

### 1. 准备环境变量

```bash
cp .env.example .env
```

`.env.example` 中每一项都有中文注释，主要包括：

| 变量 | 作用 | 默认值 |
| --- | --- | --- |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | PostgreSQL 用户名 / 密码 / 库名 | `platform` |
| `BACKEND_PORT` | 后端 API 直连端口 | `8000` |
| `ADMIN_WEB_PORT` | 管理端访问端口 | `8080` |
| `USER_WEB_PORT` | 用户端访问端口 | `8081` |
| `JWT_SECRET` | JWT 签名密钥，生产环境务必修改 | `change-me-in-production` |
| `JWT_EXPIRE_MINUTES` | 登录令牌有效期（分钟） | `10080`（7 天） |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | 首次启动创建的管理员账号 | `admin` / `admin123` |
| `AUTO_CREATE_TABLES` | 启动时自动建表 | `true` |
| `RUN_MIGRATIONS` | 启动时先执行 `alembic upgrade head` | `false` |
| `CORS_ORIGINS` | 允许跨域的前端来源（直连后端时使用） | 三个本地地址 |
| `CONVERSATION_ARCHIVE_RETENTION_DAYS` | 已删除会话归档保留期（天），`0` 表示永久 | `90` |
| `CONVERSATION_ARCHIVE_PURGE_INTERVAL_SECONDS` | 过期归档清理任务执行间隔（秒） | `86400` |
| `CONVERSATION_ARCHIVE_PURGE_BATCH_SIZE` | 每批删除的归档会话数 | `500` |
| `LANGFUSE_ENABLED` | 是否创建 OTel provider 并导出链路追踪 | `false` |
| `LANGFUSE_PUBLIC_URL` | 管理端跳转用的 Langfuse 浏览器地址 | `http://localhost:3000` |
| `UV_IMAGE` | 后端构建使用的 uv 镜像（内网可替换） | `ghcr.io/astral-sh/uv:0.8` |

`DATABASE_URL`、`REDIS_URL` 由 compose 根据上面的配置自动生成，无需手写。

### 2. 一键构建并启动

```bash
./scripts/up.sh
```

等价于：

```bash
docker compose up -d --build
```

首次启动会自动建表并创建管理员账号。启动完成后访问：

- 管理端：<http://localhost:8080/admin/>
- 用户端：<http://localhost:8081/>
- 后端健康检查：<http://localhost:8000/health>

管理员默认账号：`admin` / `admin123`（以 `.env` 为准，生产环境务必修改）。

### 3. 常用命令

```bash
./scripts/build.sh                 # 只构建镜像
./scripts/start.sh                 # 只启动服务（不重新构建）
./scripts/down.sh                  # 停止并删除容器（保留数据）
./scripts/down.sh --volumes        # 连同数据卷一起删除（清空数据库）
./scripts/logs.sh                  # 查看全部服务日志
./scripts/logs.sh backend          # 只看后端日志

# 不使用脚本时也可以直接使用 compose：
docker compose build               # 构建镜像
docker compose up -d               # 启动服务
docker compose ps                  # 查看状态
docker compose logs -f backend     # 查看后端日志
```

### 4. 服务与数据

| 服务 | 容器端口 | 说明 |
| --- | --- | --- |
| `backend` | 8000 | FastAPI + AgentScope 运行时 |
| `admin-web` | 80 | nginx 托管管理端静态文件，并把 API 反向代理到 `backend:8000` |
| `user-web` | 80 | nginx 托管用户端静态文件，并把 API 反向代理到 `backend:8000` |
| `postgres` | 5432 | 平台数据库（仅容器网络内使用） |
| `redis` | 6379 | 消息总线（仅容器网络内使用） |

数据卷：

- `pgdata`：PostgreSQL 数据
- `redisdata`：Redis AOF 数据
- `backend_data`：挂载到后端 `/app/data`，保存工作区、Qdrant 向量库、预设技能包

#### 升级提示（2026-12-07）

`backend_data` 卷现在显式命名为 `robo-backend-data`（OpenSandbox PVC 要求 DNS-1123 卷名，不允许下划线）。从旧版本升级时，先停后端并把旧卷数据复制到新卷，否则会挂载一个空卷：

```bash
docker compose stop backend
docker volume create robo-backend-data
docker run --rm -v agent-platform_backend_data:/from \
  -v robo-backend-data:/to \
  alpine sh -c 'cp -a /from/. /to/'
docker compose up -d
```

全新部署可跳过。旧卷不会被删除，确认无误后再手动清理。

### 5. 沙箱模式（可选）

默认工具在 backend 进程内执行。启用 OpenSandbox 后，命令与文件操作在隔离容器内执行：

```bash
# 1) 构建带国内镜像源的沙箱镜像（apt/pip/npm/uv）
docker build -f docker/sandbox.Dockerfile -t robo-sandbox:latest .

# 2) 在根目录 .env 中启用
# SANDBOX_BACKEND=opensandbox
# SANDBOX_IMAGE=robo-sandbox:latest

# 3) 启动（含 OpenSandbox server）
docker compose --profile sandbox up -d --no-build

# 4) 验收
docker compose exec backend python scripts/verify_opensandbox.py
```

沙箱镜像已预烘焙 AgentScope gateway 运行时与常用 MCP；新建会话只写 session 记录并
立即返回，沙箱在工作区首次被访问（打开会话或发送第一条消息）时才创建，避免阻塞前端。
MCP/npm/pip 缓存与预设技能都按用户共享：技能解压一次，各会话只建硬链接。

完整配置、镜像源、数据迁移与排障见
[docs/operations/opensandbox-sandbox-usage.md](docs/operations/opensandbox-sandbox-usage.md)。
沙箱服务单独部署到另一台内网服务器时，见
[docs/operations/remote-sandbox-deployment.md](docs/operations/remote-sandbox-deployment.md)；
从零构建镜像、生成 API Key、逐项配置环境变量的完整教程见
[docs/operations/sandbox-service-build-guide.md](docs/operations/sandbox-service-build-guide.md)。

backend 在另一台机器、又想让文件面板与沙箱共享工作区（`hybrid`）时，
按 [docs/operations/sandbox-volume-sharing.md](docs/operations/sandbox-volume-sharing.md)
选择 NFS / SMB / 同机部署 / `full`；`192.168.1.85` 的 NFS、server 配置、
compose 与导出脚本示例在
[docs/operations/examples/remote-sandbox-85/](docs/operations/examples/remote-sandbox-85/)。

**从零开始的完整教程**（远程 NFS 与本地沙箱两种形态、逐项环境变量、镜像构建、
NFS 配置、一键启动、验收与排障）见
[docs/operations/沙箱部署完整教程.md](docs/operations/沙箱部署完整教程.md)。

一键启动脚本：

```bash
# 本地服务 + 本地沙箱 + 本地工作区（命名卷）
bash scripts/up-local-sandbox.sh

# 本地服务 + 远程沙箱 + NFS 共享卷（不启用 Langfuse）
bash scripts/up-remote-nfs.sh
```

> 使用 NFS 共享卷后，backend 必须带 override 启动：
> `docker compose -f docker-compose.yml -f docker-compose.nfs.yml up -d --no-build backend`。
> `./scripts/start.sh` 只加载 base compose，会把 backend 挂回本地空卷，
> 文件面板将看不到远程数据。

### 6. 链路追踪（Langfuse，可选）

默认不启用，后端不创建 OTel provider，无额外开销。需要在本机自托管 Langfuse 时：

```bash
# 首次使用前在 .env 中设置 LANGFUSE_ENABLED=true，
# 并在 Langfuse UI → Settings → API Keys 生成密钥后填入 LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY。
# 该 profile 会额外拉起 langfuse-web、langfuse-worker、ClickHouse、MinIO 和建库任务；
# 不指定 --profile 时 docker compose up -d 行为完全不变。
LANGFUSE_ENABLED=true docker compose --profile langfuse up -d
```

Langfuse 管理界面访问 <http://localhost:3000>。若只连接外部 Langfuse，无需该 profile，
仅需设置 `LANGFUSE_HOST`、`LANGFUSE_PUBLIC_URL` 与密钥变量。

几点注意：

- 填好 `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` 后需重启后端（重新执行
  `docker compose up -d`）才会生效；密钥缺失时后端只打印警告并保持关闭。
- 会话过滤链接需要 `LANGFUSE_PUBLIC_URL` 与 `LANGFUSE_PROJECT_ID`；缺少 project id
  时链接会退化为 Langfuse 首页。
- 修改 `LANGFUSE_WEB_PORT` 时，`LANGFUSE_NEXTAUTH_URL` 必须同步为实际的 Web 端口。
- 启用 Langfuse 后，会话内容会通过 AgentScope 内置的 tracing span 导出；平台中间件
  本身只补充 id 维度。

## 方式二：本地开发

### 0. 基础设施

```bash
docker compose up -d postgres redis
```

### 1. 后端

```bash
cd backend
cp .env.example .env      # 所有后端环境变量都在这里配置
uv sync
uv run python -m agent_platform
```

后端监听 `http://localhost:8000`。首次启动自动建表并创建管理员：

- 用户名：`admin`
- 密码：`admin123`

生产环境务必修改 `.env` 中的 `JWT_SECRET` 和 `ADMIN_PASSWORD`。

### 2. 管理端

```bash
cd admin-web
pnpm install
pnpm dev
```

打开 `http://localhost:5174/admin/`，用管理员登录。

### 3. 用户端

```bash
cd user-web
pnpm install
pnpm dev
```

打开 `http://localhost:5173`，用管理员在管理端创建的普通用户登录。

## 首次配置顺序

1. 管理端 → 模型凭据：新建一个 OpenAI 兼容凭据（API Key、Base URL）
2. 管理端 → 知识库（可选）：新建知识库并上传文档
3. 管理端 → MCP市场 / 技能市场：先把可复用的 MCP 和技能集中维护好
   - MCP市场：手动添加配置，或从 MCP 源安装
     - 内置 MCP 源：GitHub MCP Registry、魔搭 ModelScope（约 1.3 万个 MCP）
     - 腾讯云 MCP 广场只提供 README 与源码地址，没有可直接执行的连接配置，
       因此未作为自动安装源；需要时请用"手动添加"填写配置
   - 技能市场：上传本地技能压缩包，或从社区安装（ClawHub / SkillHub）
   - 市场条目与智能体无关，安装一次即可被多个智能体复用
4. 管理端 → 智能体：新建智能体。创建后会自动打开"配置"抽屉，在其中配置：
   - 模型（主模型 / 备用模型）
   - 语音（TTS / ASR / 实时语音）
   - 知识库
   - MCP：只能从「MCP市场」绑定已有条目
   - 技能：只能从「技能市场」绑定已有条目
5. 管理端 → 用户管理：新建普通用户
6. 对用户点击"分配智能体"，把上一步的智能体移到右侧
7. 用户端用该用户登录，新建会话即自动套用管理端配置；用户不能修改模型、
   MCP、技能、知识库或语音设置

## 测试

```bash
cd backend
uv run pytest -v
```

## 目录

```
backend/      FastAPI + 平台表 + AgentScope 运行时
admin-web/    管理端
user-web/     用户端
docker/       镜像构建与 nginx 配置
scripts/      一键构建 / 启动 / 停止 / 日志脚本
docs/         使用说明与运维文档
```
