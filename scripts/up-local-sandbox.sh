#!/usr/bin/env bash
# 一键启动：本地服务 + 本地 OpenSandbox + 本地工作区（命名卷）。
#
# 适用场景：
#   - backend、opensandbox-server、沙箱容器都在本机同一个 Docker daemon 上；
#   - 工作区使用本机命名卷 agent-platform-backend-data，不涉及 NFS；
#   - 不启用 Langfuse（不传 --profile langfuse）。
#
# 前置：
#   .env 中至少要有：
#     SANDBOX_BACKEND=opensandbox
#     SANDBOX_DOMAIN=opensandbox-server:8090
#     SANDBOX_MOUNT_MODE=pvc
#     SANDBOX_VOLUME_NAME=agent-platform-backend-data
#     SANDBOX_RUNTIME_MODE=full        # 或 hybrid（同机 pvc 也支持）
#
# 用法：
#   bash scripts/up-local-sandbox.sh
#   bash scripts/up-local-sandbox.sh --no-build    # 跳过镜像构建
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ ! -f .env ]]; then
    echo "[up-local-sandbox] 未找到 .env，已从 .env.example 复制。"
    echo "                   请先按教程改成“本地沙箱 + 本地工作区”配置。"
    cp .env.example .env
fi

env_value() {
    grep -E "^$1=" .env | head -n1 | cut -d= -f2- || true
}

SANDBOX_BACKEND_VALUE="$(env_value SANDBOX_BACKEND)"
SANDBOX_DOMAIN_VALUE="$(env_value SANDBOX_DOMAIN)"
SANDBOX_MOUNT_VALUE="$(env_value SANDBOX_MOUNT_MODE)"

if [[ "${SANDBOX_BACKEND_VALUE:-local}" != "opensandbox" ]]; then
    echo "[up-local-sandbox] 错误：SANDBOX_BACKEND=${SANDBOX_BACKEND_VALUE:-local}，应为 opensandbox。" >&2
    echo "                   本地沙箱请参考 docs/operations/沙箱部署完整教程.md 第二部分。" >&2
    exit 1
fi

if [[ "${SANDBOX_DOMAIN_VALUE:-}" != opensandbox-server:* ]]; then
    echo "[up-local-sandbox] 错误：SANDBOX_DOMAIN=${SANDBOX_DOMAIN_VALUE:-<空>}，本地沙箱应为 opensandbox-server:8090。" >&2
    exit 1
fi

if [[ "${SANDBOX_MOUNT_VALUE:-pvc}" != "pvc" ]]; then
    echo "[up-local-sandbox] 警告：SANDBOX_MOUNT_MODE=${SANDBOX_MOUNT_VALUE}，本地工作区推荐 pvc。" >&2
fi

# 本地沙箱镜像必须存在；不存在就按仓库 Dockerfile 构建。
if ! docker image inspect agent-platform-sandbox:latest >/dev/null 2>&1; then
    echo "[up-local-sandbox] 未找到 agent-platform-sandbox:latest，开始构建（约 5–15 分钟）..."
    docker build -f docker/sandbox.Dockerfile -t agent-platform-sandbox:latest .
else
    echo "[up-local-sandbox] 已存在 agent-platform-sandbox:latest，跳过沙箱镜像构建。"
fi

BUILD_FLAG="--build"
for arg in "$@"; do
    case "$arg" in
        --no-build) BUILD_FLAG="--no-build" ;;
    esac
done

echo "[up-local-sandbox] 启动全部服务（含 opensandbox-server，不含 langfuse）..."
docker compose --profile sandbox up -d "$BUILD_FLAG"
docker compose --profile sandbox ps

admin_port="$(docker compose --profile sandbox port admin-web 80 | awk -F: '{print $NF}')"
user_port="$(docker compose --profile sandbox port user-web 80 | awk -F: '{print $NF}')"
api_port="$(docker compose --profile sandbox port backend 8000 | awk -F: '{print $NF}')"
server_port="$(docker compose --profile sandbox port opensandbox-server 8090 | awk -F: '{print $NF}')"

echo
echo "管理端:            http://localhost:${admin_port}/admin/"
echo "用户端:            http://localhost:${user_port}/"
echo "后端健康检查:      http://localhost:${api_port}/health"
echo "OpenSandbox 控制面: http://127.0.0.1:${server_port}/health（仅本机）"
echo
echo "验收：docker compose --profile sandbox exec backend python scripts/verify_opensandbox.py"
