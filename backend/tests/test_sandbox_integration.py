import os
import shutil
from pathlib import Path

import pytest

from agent_platform.config import Settings
from agent_platform.workspace_factory import build_workspace_manager

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("SANDBOX_INTEGRATION") != "1",
        reason="set SANDBOX_INTEGRATION=1 with a running OpenSandbox server",
    ),
]


async def test_sandbox_roundtrip_with_mounted_workspace():
    settings = Settings()
    assert settings.sandbox_backend == "opensandbox"

    manager = build_workspace_manager(settings)
    user_id = "integration-user"
    workspace_id = "a" * 32
    host_root = Path(settings.workspace_dir) / user_id

    try:
        workspace = await manager.get_workspace(
            user_id,
            "integration-agent",
            "integration-session",
            workspace_id,
        )
        backend = workspace.get_backend()
        sandbox_path = f"/workspace/{workspace_id}/roundtrip.txt"

        await backend.write_file(sandbox_path, b"from-sandbox")
        assert (
            host_root / workspace_id / "roundtrip.txt"
        ).read_text(encoding="utf-8") == "from-sandbox"
        assert await backend.read_file(sandbox_path) == b"from-sandbox"
    finally:
        await manager.purge(workspace_id)
        shutil.rmtree(host_root, ignore_errors=True)
