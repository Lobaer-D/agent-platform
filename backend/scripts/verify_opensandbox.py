"""Phase 1 OpenSandbox 验收脚本（在 backend 容器内运行）。

    docker compose exec -e SANDBOX_BACKEND=opensandbox \\
      backend python scripts/verify_opensandbox.py
"""

import asyncio
import shutil
from pathlib import Path

from agent_platform.config import Settings
from agent_platform.workspace_factory import build_workspace_manager


async def main() -> None:
    settings = Settings()
    assert settings.sandbox_backend == "opensandbox", (
        "set SANDBOX_BACKEND=opensandbox before running"
    )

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
        host_file = host_root / workspace_id / "roundtrip.txt"
        assert host_file.read_text(encoding="utf-8") == "from-sandbox"
        assert await backend.read_file(sandbox_path) == b"from-sandbox"
        print(f"OK: {host_file}")
    finally:
        await manager.purge(workspace_id)
        shutil.rmtree(host_root, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
