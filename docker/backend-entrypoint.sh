#!/bin/sh
# 后端容器入口：按需执行数据库迁移，然后启动 uvicorn。
set -eu

if [ "${RUN_MIGRATIONS:-false}" = "true" ]; then
    echo "[entrypoint] RUN_MIGRATIONS=true，执行 alembic upgrade head ..."
    alembic upgrade head
fi

exec "$@"
