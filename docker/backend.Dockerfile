# 后端镜像：Python 3.13 + uv，从 backend/uv.lock 安装生产依赖。
#
# 构建上下文是仓库根目录（见 docker-compose.yml 的 context: .）。
# 如需换 uv 镜像源：docker compose build --build-arg UV_IMAGE=<镜像> backend
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.8
FROM ${UV_IMAGE} AS uv

FROM python:3.13-slim AS builder

COPY --from=uv /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app

# 先只复制依赖清单，充分利用 Docker 层缓存。
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# 再复制源码并安装项目本身。
COPY backend/ ./
RUN uv sync --frozen --no-dev

FROM python:3.13-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

COPY --from=builder /app /app
COPY docker/backend-entrypoint.sh /usr/local/bin/backend-entrypoint.sh
# Node.js 供 stdio MCP 使用（平台预设里以 npx 启动的 MCP，如 amap-maps，
# 需要容器内存在 node/npx）；同时预装常用 MCP 包，避免运行时联网下载。
RUN apt-get update \
    && apt-get install -y --no-install-recommends nodejs npm \
    && npm install -g @amap/amap-maps-mcp-server \
    && npm cache clean --force \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*
RUN chmod +x /usr/local/bin/backend-entrypoint.sh \
    && mkdir -p /app/data

EXPOSE 8000

# 容器内自检，compose 也复用同一健康检查逻辑。
HEALTHCHECK --interval=15s --timeout=5s --start-period=60s --retries=5 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

ENTRYPOINT ["backend-entrypoint.sh"]
CMD ["python", "-m", "agent_platform"]
