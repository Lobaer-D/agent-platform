#!/usr/bin/env bash
# 停止并删除全部容器（保留数据卷）。
# 用法：
#   ./scripts/down.sh                   # 停止并删除容器
#   ./scripts/down.sh --volumes         # 同时删除数据卷（会清空数据库与运行数据）
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

docker compose down "$@"
