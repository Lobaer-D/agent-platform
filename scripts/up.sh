#!/usr/bin/env bash
# 一键构建镜像并后台启动全部服务。
# 用法：
#   ./scripts/up.sh                     # 构建并启动全部
#   ./scripts/up.sh --no-cache          # 不使用缓存构建
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

"$ROOT_DIR/scripts/build.sh" "$@"
"$ROOT_DIR/scripts/start.sh"
