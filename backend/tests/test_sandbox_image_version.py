"""Guard the sandbox image's pre-baked agentscope version.

The image bakes AgentScope's gateway runtime at build time so a new
sandbox skips the slow bootstrap. The baked version must match the
version the backend actually runs, otherwise the gateway script and
its venv can drift apart.
"""

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = REPO_ROOT / "docker" / "sandbox.Dockerfile"
UV_LOCK = REPO_ROOT / "backend" / "uv.lock"


def _read(path: Path) -> str:
    if not path.is_file():
        pytest.skip(f"{path} not available in this checkout")
    return path.read_text(encoding="utf-8")


def test_sandbox_image_agentscope_version_matches_lock():
    dockerfile = _read(DOCKERFILE)
    lock = _read(UV_LOCK)

    build_arg = re.search(
        r"^ARG AGENTSCOPE_VERSION=([0-9]+\.[0-9]+\.[0-9]+)$",
        dockerfile,
        re.MULTILINE,
    )
    locked = re.search(
        r'^name = "agentscope"\nversion = "([^"]+)"',
        lock,
        re.MULTILINE,
    )

    assert build_arg is not None, "missing AGENTSCOPE_VERSION build arg"
    assert locked is not None, "agentscope version missing from uv.lock"
    assert build_arg.group(1) == locked.group(1), (
        "docker/sandbox.Dockerfile AGENTSCOPE_VERSION "
        f"({build_arg.group(1)}) must match backend/uv.lock "
        f"({locked.group(1)})"
    )
