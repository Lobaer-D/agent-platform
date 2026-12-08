from unittest.mock import AsyncMock

from agent_platform.app.config import Settings
from agent_platform.spaces.service import remove_space_dir, space_dir
from agent_platform.workspace.manager import SpacedLocalWorkspaceManager


async def test_remove_space_dir_purges_before_deleting(tmp_path):
    settings = Settings(
        workspace_dir=str(tmp_path / "workspaces"),
        data_dir=str(tmp_path / "data"),
    )
    manager = SpacedLocalWorkspaceManager(basedir=settings.workspace_dir)
    manager.purge = AsyncMock()
    space_id = "a" * 32
    space_dir(settings, "user-1", space_id).mkdir(parents=True)

    await remove_space_dir(manager, settings, "user-1", space_id)

    manager.purge.assert_awaited_once_with(space_id)
    assert not space_dir(settings, "user-1", space_id).exists()
