"""空间目录与所有权相关的共享工具。"""

import re
import shutil
from pathlib import Path

from ..app.config import Settings

#: 空间 ID 同时是 ``workspace_id``，必须能安全用作目录名。
SPACE_ID_RE = re.compile(r"^[0-9a-f]{32}$")

#: 工作区内部目录，不算“用户文件”。
_INTERNAL_ROOTS = {"skills", "sessions", "data", ".mcp"}


def is_valid_space_id(space_id: str) -> bool:
    """Whether ``space_id`` is safe to use as a workspace directory."""
    return bool(SPACE_ID_RE.fullmatch(space_id))


def _is_safe_component(value: str) -> bool:
    return (
        bool(value)
        and value not in (".", "..")
        and "\x00" not in value
        and "/" not in value
        and "\\" not in value
        and Path(value).name == value
    )


def space_dir(settings: Settings, user_id: str, space_id: str) -> Path:
    """Absolute path of a user's space workspace directory."""
    if not is_valid_space_id(space_id) or not _is_safe_component(user_id):
        raise ValueError(f"Invalid space id: {space_id!r}")
    return Path(settings.workspace_dir).resolve() / user_id / space_id


def _space_roots(settings: Settings, user_id: str, space_id: str) -> tuple[Path, Path]:
    """Current user-level root plus the pre-upgrade top-level root."""
    return (
        space_dir(settings, user_id, space_id),
        Path(settings.workspace_dir).resolve() / space_id,
    )


def has_user_files(settings: Settings, user_id: str, space_id: str) -> bool:
    """Whether the space root holds anything outside system directories."""
    for root in _space_roots(settings, user_id, space_id):
        if not root.is_dir():
            continue
        for entry in root.iterdir():
            if entry.name in _INTERNAL_ROOTS:
                continue
            if entry.name.startswith(".skill-staging-"):
                continue
            return True
    return False


async def remove_space_dir(
    manager,
    settings: Settings,
    user_id: str,
    space_id: str,
) -> None:
    """Close any cached workspace and delete its directory."""
    await manager.close(space_id)
    await manager.purge(space_id)
    for root in _space_roots(settings, user_id, space_id):
        shutil.rmtree(root, ignore_errors=True)
