"""空间目录与所有权相关的共享工具。"""

import re
import shutil
from pathlib import Path

from .config import Settings

#: 空间 ID 同时是 ``workspace_id``，必须能安全用作目录名。
SPACE_ID_RE = re.compile(r"^[0-9a-f]{32}$")

#: 工作区内部目录，不算“用户文件”。
_INTERNAL_ROOTS = {"skills", "sessions", "data", ".mcp"}


def is_valid_space_id(space_id: str) -> bool:
    """Whether ``space_id`` is safe to use as a workspace directory."""
    return bool(SPACE_ID_RE.fullmatch(space_id))


def space_dir(settings: Settings, space_id: str) -> Path:
    """Absolute path of a space's workspace directory."""
    if not is_valid_space_id(space_id):
        raise ValueError(f"Invalid space id: {space_id!r}")
    return Path(settings.workspace_dir).resolve() / space_id


def has_user_files(settings: Settings, space_id: str) -> bool:
    """Whether the space root holds anything outside system directories."""
    root = space_dir(settings, space_id)
    if not root.is_dir():
        return False
    for entry in root.iterdir():
        if entry.name in _INTERNAL_ROOTS:
            continue
        if entry.name.startswith(".skill-staging-"):
            continue
        return True
    return False


async def remove_space_dir(manager, settings: Settings, space_id: str) -> None:
    """Close any cached workspace and delete its directory."""
    await manager.close(space_id)
    shutil.rmtree(space_dir(settings, space_id), ignore_errors=True)
