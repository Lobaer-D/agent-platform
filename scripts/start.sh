#!/usr/bin/env bash
# 一键后台启动全部服务（不重新构建镜像）。
# 用法：
#   ./scripts/start.sh                  # 启动全部
#   ./scripts/start.sh backend          # 只启动某个服务
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ ! -f .env ]]; then
    cp .env.example .env
    echo "[start] 未找到 .env，已从 .env.example 复制（默认值可直接使用）。"
fi

docker compose up -d --remove-orphans "$@"
docker compose ps

# 端口以 compose 实际映射为准（来自 .env），脚本本身不 export 变量。
admin_port="$(docker compose port admin-web 80 | awk -F: '{print $NF}')"
user_port="$(docker compose port user-web 80 | awk -F: '{print $NF}')"
api_port="$(docker compose port backend 8000 | awk -F: '{print $NF}')"

echo
echo "管理端: http://localhost:${admin_port}/admin/"
echo "用户端: http://localhost:${user_port}/"
echo "后端API: http://localhost:${api_port}/health"
