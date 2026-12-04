import os
from pathlib import Path

import pytest

from agent_platform.workspace_manager import (
    DEFAULT_WORKSPACE_DIR,
    SpacedLocalWorkspaceManager,
)


async def test_workdir_is_keyed_by_workspace_id(tmp_path):
    manager = SpacedLocalWorkspaceManager(basedir=str(tmp_path))
    workspace_id = "a" * 32

    ws = await manager.get_workspace(
        "user-1",
        "agent-1",
        "session-1",
        workspace_id,
    )

    assert Path(ws.workdir).resolve() == (tmp_path / workspace_id).resolve()
    assert (tmp_path / workspace_id).is_dir()
    assert not (tmp_path / "agent-1").exists()
    await manager.close(workspace_id)


async def test_same_workspace_id_reuses_instance_and_isolates_dirs(tmp_path):
    manager = SpacedLocalWorkspaceManager(basedir=str(tmp_path))
    first = await manager.get_workspace("u", "agent", "s1", "b" * 32)
    again = await manager.get_workspace("u", "agent", "s2", "b" * 32)
    other = await manager.get_workspace("u", "agent", "s3", "c" * 32)

    assert first is again
    assert first is not other
    assert os.path.realpath(first.workdir) != os.path.realpath(other.workdir)
    await manager.close("b" * 32)
    await manager.close("c" * 32)


async def test_temporary_workspace_lives_under_default_dir(tmp_path):
    manager = SpacedLocalWorkspaceManager(basedir=str(tmp_path))
    first = await manager.get_workspace("u", "agent", "s1", "tmp_" + "d" * 32)
    second = await manager.get_workspace("u", "agent", "s2", "tmp_" + "e" * 32)

    assert Path(first.workdir).resolve() == (
        tmp_path / DEFAULT_WORKSPACE_DIR / ("d" * 32)
    ).resolve()
    assert Path(second.workdir).resolve() == (
        tmp_path / DEFAULT_WORKSPACE_DIR / ("e" * 32)
    ).resolve()
    assert first is not second
    assert Path(first.workdir) != Path(second.workdir)
    # No top-level space directory is created for temporary sessions.
    assert not (tmp_path / ("tmp_" + "d" * 32)).exists()

    await manager.close("tmp_" + "d" * 32)
    await manager.close("tmp_" + "e" * 32)


@pytest.mark.parametrize(
    "workspace_id",
    [
        "..",
        "../escape",
        "/etc",
        "a/b",
        "a\\b",
        "tmp_",
        "tmp_..",
        "tmp_../escape",
        "tmp_a/b",
        "tmp_a\\b",
    ],
)
async def test_invalid_workspace_id_is_rejected(tmp_path, workspace_id):
    manager = SpacedLocalWorkspaceManager(basedir=str(tmp_path))
    try:
        with pytest.raises(ValueError):
            await manager.get_workspace(
                "user-1", "agent-1", "session-1", workspace_id
            )

        # Nothing may be created outside (or inside) the base directory.
        assert (tmp_path.parent / "escape").exists() is False
        assert list(tmp_path.iterdir()) == []
    finally:
        await manager.close(workspace_id)


async def test_create_workspace_uses_workspace_id_directory(tmp_path):
    manager = SpacedLocalWorkspaceManager(basedir=str(tmp_path))
    ws = await manager.create_workspace("user-1", "agent-1", "session-1")

    assert Path(ws.workdir).name == ws.workspace_id
    assert Path(ws.workdir).is_dir()
    assert not (tmp_path / "agent-1").exists()
    await manager.close(ws.workspace_id)
