#!/usr/bin/env bash
# 持续查看服务日志。
# 用法：
#   ./scripts/logs.sh                   # 全部服务
#   ./scripts/logs.sh backend           # 只看后端
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

docker compose logs -f --tail=200 "$@"
