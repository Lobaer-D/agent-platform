#!/usr/bin/env bash
# 在沙箱服务器（192.168.1.85）上创建 NFS 共享目录并导出。
#
# 用法（需要 root）：
#   sudo DATA_ROOT=/home/asd/agent-platform-data \
#        CLIENT_CIDR=192.168.0.0/16 \
#        bash setup-nfs.sh
#
# 可选：
#   COPY_EXISTING=0  跳过从 Docker 卷复制已有工作区
#   WORKSPACE_VOLUME=agent-platform-backend-data
#   CACHE_VOLUME=agent-platform-sandbox-cache
#
# 脚本是幂等的：目录已存在、导出已配置、数据已复制时会跳过对应步骤。

set -euo pipefail

DATA_ROOT="${DATA_ROOT:-/home/asd/agent-platform-data}"
CLIENT_CIDR="${CLIENT_CIDR:-192.168.0.0/16}"
WORKSPACE_VOLUME="${WORKSPACE_VOLUME:-agent-platform-backend-data}"
CACHE_VOLUME="${CACHE_VOLUME:-agent-platform-sandbox-cache}"
COPY_EXISTING="${COPY_EXISTING:-1}"
EXPORTS_FILE="${EXPORTS_FILE:-/etc/exports}"

WORKSPACES_DIR="${DATA_ROOT}/workspaces"
CACHE_DIR="${DATA_ROOT}/sandbox-cache"

if [[ "${EUID}" -ne 0 ]]; then
  echo "请用 root 运行：sudo DATA_ROOT=... bash $0" >&2
  exit 1
fi

mkdir -p "${WORKSPACES_DIR}" "${CACHE_DIR}"

volume_exists() {
  docker volume inspect "$1" >/dev/null 2>&1
}

dir_is_empty() {
  [[ -z "$(find "$1" -mindepth 1 -maxdepth 1 -print -quit 2>/dev/null)" ]]
}

if [[ "${COPY_EXISTING}" == "1" ]]; then
  if volume_exists "${WORKSPACE_VOLUME}" && dir_is_empty "${WORKSPACES_DIR}"; then
    echo "复制 ${WORKSPACE_VOLUME}:/workspaces -> ${WORKSPACES_DIR}"
    docker run --rm \
      -v "${WORKSPACE_VOLUME}:/from" \
      -v "${WORKSPACES_DIR}:/to" \
      alpine sh -c 'cp -a /from/workspaces/. /to/'
  else
    echo "跳过工作区复制（卷不存在或目标非空）"
  fi

  if volume_exists "${CACHE_VOLUME}" && dir_is_empty "${CACHE_DIR}"; then
    echo "复制 ${CACHE_VOLUME}:/ -> ${CACHE_DIR}"
    docker run --rm \
      -v "${CACHE_VOLUME}:/from" \
      -v "${CACHE_DIR}:/to" \
      alpine sh -c 'cp -a /from/. /to/'
  else
    echo "跳过缓存复制（卷不存在或目标非空）"
  fi
fi

add_export() {
  local path="$1"
  local line="${path} ${CLIENT_CIDR}(rw,sync,no_subtree_check,no_root_squash,insecure)"
  if grep -qF "${line}" "${EXPORTS_FILE}"; then
    echo "导出已存在：${path}"
  else
    echo "添加导出：${line}"
    printf '%s\n' "${line}" >> "${EXPORTS_FILE}"
  fi
}

touch "${EXPORTS_FILE}"
add_export "${WORKSPACES_DIR}"
add_export "${CACHE_DIR}"

exportfs -ra
systemctl enable --now nfs-server 2>/dev/null || systemctl enable --now nfs 2>/dev/null || true

echo
echo "NFS 导出："
exportfs -v
echo
echo "目录大小："
du -sh "${WORKSPACES_DIR}" "${CACHE_DIR}"
echo
echo "完成。backend 侧使用："
echo "  NFS_WORKSPACES_EXPORT=${WORKSPACES_DIR}"
echo "  NFS_CACHE_EXPORT=${CACHE_DIR}"
echo "沙箱侧使用："
echo "  SANDBOX_HOST_WORKSPACE_ROOT=${WORKSPACES_DIR}"
echo "  SANDBOX_HOST_CACHE_ROOT=${CACHE_DIR}/users"
echo "并把 ${DATA_ROOT} 加入 server config.toml 的 [storage] allowed_host_paths。"
