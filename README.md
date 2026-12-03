# 智能体平台

基于 AgentScope 2.0 的企业内部智能体平台骨架。

## 组成

- `backend/`：FastAPI 主应用，复用 `agentscope.app.create_app()`，提供 JWT 认证、用户/分配/统计/审计 API
- `admin-web/`：管理端（React + Ant Design），端口 5174
- `user-web/`：用户端（改造自 AgentScope web_ui），端口 5173
- `agentscope-main/`：可选的 AgentScope 本地源码，仅作参考；后端依赖从 PyPI 安装（`agentscope>=2.0.12,<2.1`），不纳入 git

## 环境要求

- Python ≥ 3.11
- Node ≥ 20，pnpm
- uv
- Docker（PostgreSQL 与 Redis）

## 启动

### 0. 基础设施

```bash
docker compose up -d
```

默认启动 PostgreSQL 16（`platform/platform@localhost:5432/platform`）与
Redis 7（`localhost:6379`）。

### 1. 后端

```bash
cd backend
cp ../.env.example .env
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
3. 管理端 → 智能体：新建智能体。创建后会自动打开"配置"抽屉，在其中配置：
   - 模型（主模型 / 备用模型）
   - 语音（TTS / ASR / 实时语音）
   - 知识库
   - MCP（手动填写配置，或从 MCP 源安装）
   - 技能（上传压缩包，或从 ClawHub 安装）
4. 管理端 → 用户管理：新建普通用户
5. 对用户点击"分配智能体"，把上一步的智能体移到右侧
6. 用户端用该用户登录，新建会话即自动套用管理端配置；用户不能修改模型、
   MCP、技能、知识库或语音设置

## 生产部署

- `DATABASE_URL` 指向 PostgreSQL：`postgresql+asyncpg://user:pass@host:5432/platform`
- `REDIS_URL` 指向 Redis；多进程部署必须使用 Redis 消息总线
- `AUTO_CREATE_TABLES=false`，部署时执行：
  ```bash
  cd backend
  uv run alembic upgrade head
  ```
- 构建前端后设置 `USER_WEB_DIST`、`ADMIN_WEB_DIST` 为 `dist` 绝对路径，后端会托管静态文件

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
docs/         设计文档与实施计划
```
