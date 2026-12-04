#!/usr/bin/env bash
# 一键构建全部镜像（backend / admin-web / user-web）。
# 用法：
#   ./scripts/build.sh                  # 构建全部
#   ./scripts/build.sh backend          # 只构建某个服务
#   ./scripts/build.sh --no-cache       # 不使用缓存
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ ! -f .env ]]; then
    cp .env.example .env
    echo "[build] 未找到 .env，已从 .env.example 复制（默认值可直接使用）。"
fi

docker compose build "$@"
