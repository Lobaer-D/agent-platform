#!/usr/bin/env bash
# 一键启动：本地服务 + 远程 OpenSandbox + NFS 共享卷（不启用 Langfuse）。
#
# 与 scripts/start.sh 的区别：
#   - 始终带 -f docker-compose.nfs.yml，backend 才会挂远程 NFS 工作区；
#   - 不启用 langfuse profile；
#   - 启动前校验 .env 里的远程沙箱 / NFS 变量是否齐全。
#
# 用法：
#   bash scripts/up-remote-nfs.sh
#   bash scripts/up-remote-nfs.sh --no-build
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ ! -f .env ]]; then
    echo "[up-remote-nfs] 错误：缺少 .env。请先按教程复制并填写 .env。" >&2
    exit 1
fi

env_value() {
    grep -E "^$1=" .env | head -n1 | cut -d= -f2- || true
}

require_non_empty() {
    local key="$1"
    if [[ -z "$(env_value "$key")" ]]; then
        echo "[up-remote-nfs] 错误：.env 缺少 $key。" >&2
        exit 1
    fi
}

require_non_empty SANDBOX_BACKEND
require_non_empty SANDBOX_DOMAIN
require_non_empty NFS_SERVER
require_non_empty NFS_WORKSPACES_EXPORT
require_non_empty NFS_CACHE_EXPORT

if [[ "$(env_value SANDBOX_BACKEND)" != "opensandbox" ]]; then
    echo "[up-remote-nfs] 错误：SANDBOX_BACKEND 应为 opensandbox。" >&2
    exit 1
fi

if [[ "$(env_value SANDBOX_RUNTIME_MODE)" == "hybrid" ]]; then
    require_non_empty SANDBOX_HOST_WORKSPACE_ROOT
    require_non_empty SANDBOX_HOST_CACHE_ROOT
fi

BUILD_FLAG="--build"
for arg in "$@"; do
    case "$arg" in
        --no-build) BUILD_FLAG="--no-build" ;;
    esac
done

echo "[up-remote-nfs] 启动 backend + 前端 + postgres/redis（NFS override，不含 langfuse）..."
docker compose -f docker-compose.yml -f docker-compose.nfs.yml up -d "$BUILD_FLAG"
docker compose -f docker-compose.yml -f docker-compose.nfs.yml ps

admin_port="$(docker compose -f docker-compose.yml -f docker-compose.nfs.yml port admin-web 80 | awk -F: '{print $NF}')"
user_port="$(docker compose -f docker-compose.yml -f docker-compose.nfs.yml port user-web 80 | awk -F: '{print $NF}')"
api_port="$(docker compose -f docker-compose.yml -f docker-compose.nfs.yml port backend 8000 | awk -F: '{print $NF}')"

echo
echo "管理端:       http://localhost:${admin_port}/admin/"
echo "用户端:       http://localhost:${user_port}/"
echo "后端健康检查: http://localhost:${api_port}/health"
echo "远程沙箱控制面: $(env_value SANDBOX_PROTOCOL)://$(env_value SANDBOX_DOMAIN)/health"
echo
echo "注意：以后重启 backend 也必须带 -f docker-compose.nfs.yml，"
echo "      否则会挂回本地空卷，文件面板看不到远程工作区。"
