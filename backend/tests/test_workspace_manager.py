import os
from pathlib import Path

import pytest

from agent_platform.app.config import Settings
from agent_platform.workspace.manager import (
    DEFAULT_WORKSPACE_DIR,
    SHARED_WORKSPACE_ID,
    SpacedLocalWorkspaceManager,
    session_workspace_id,
)


async def test_workdir_is_keyed_by_user_and_workspace_id(tmp_path):
    manager = SpacedLocalWorkspaceManager(basedir=str(tmp_path))
    workspace_id = "a" * 32

    ws = await manager.get_workspace(
        "user-1",
        "agent-1",
        "session-1",
        workspace_id,
    )

    assert Path(ws.workdir).resolve() == (
        tmp_path / "user-1" / workspace_id
    ).resolve()
    assert (tmp_path / "user-1" / workspace_id).is_dir()
    assert not (tmp_path / workspace_id).exists()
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


async def test_get_workspace_invokes_preparer(tmp_path):
    manager = SpacedLocalWorkspaceManager(basedir=str(tmp_path))
    calls = []

    class FakePreparer:
        async def ensure(self, user_id, agent_id, session_id, workspace):
            calls.append((user_id, agent_id, session_id, workspace))

    manager.set_workspace_preparer(FakePreparer())

    first = await manager.get_workspace("u", "agent", "s1", "b" * 32)

    assert calls == [("u", "agent", "s1", first)]
    await manager.close("b" * 32)


async def test_temporary_workspace_lives_under_default_dir(tmp_path):
    manager = SpacedLocalWorkspaceManager(basedir=str(tmp_path))
    first = await manager.get_workspace("u", "agent", "s1", "tmp_" + "d" * 32)
    second = await manager.get_workspace("u", "agent", "s2", "tmp_" + "e" * 32)

    assert Path(first.workdir).resolve() == (
        tmp_path / "u" / DEFAULT_WORKSPACE_DIR / ("d" * 32)
    ).resolve()
    assert Path(second.workdir).resolve() == (
        tmp_path / "u" / DEFAULT_WORKSPACE_DIR / ("e" * 32)
    ).resolve()
    assert first is not second
    assert Path(first.workdir) != Path(second.workdir)
    # No top-level space directory is created for temporary sessions.
    assert not (tmp_path / ("tmp_" + "d" * 32)).exists()

    await manager.close("tmp_" + "d" * 32)
    await manager.close("tmp_" + "e" * 32)


def test_users_get_separate_directories(tmp_path):
    manager = SpacedLocalWorkspaceManager(basedir=str(tmp_path))
    workspace_id = "b" * 32

    # Workspace ids are globally unique in the platform (space primary
    # keys, session-based temp ids), but the directory layout still puts
    # each user's copy under their own directory.
    first = Path(manager.workspace_dir("user-1", workspace_id)).resolve()
    second = Path(manager.workspace_dir("user-2", workspace_id)).resolve()

    assert first == (tmp_path / "user-1" / workspace_id).resolve()
    assert second == (tmp_path / "user-2" / workspace_id).resolve()
    assert first != second
    assert Path(manager.user_root_dir("user-1")).resolve() != Path(
        manager.user_root_dir("user-2")
    ).resolve()


async def test_legacy_workspace_directory_is_migrated_under_the_user(tmp_path):
    manager = SpacedLocalWorkspaceManager(basedir=str(tmp_path))
    workspace_id = "c" * 32
    legacy = tmp_path / workspace_id
    legacy.mkdir()
    (legacy / "kept.txt").write_text("hello", encoding="utf-8")

    ws = await manager.get_workspace("user-1", "agent", "s1", workspace_id)

    assert Path(ws.workdir).resolve() == (
        tmp_path / "user-1" / workspace_id
    ).resolve()
    assert (tmp_path / "user-1" / workspace_id / "kept.txt").read_text(
        encoding="utf-8"
    ) == "hello"
    assert not legacy.exists()
    await manager.close(workspace_id)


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


def test_session_workspace_id_defaults_to_temporary_ids():
    settings = Settings(_env_file=None)

    assert session_workspace_id(settings, session_id="s1") == "tmp_s1"
    assert (
        session_workspace_id(settings, session_id="s1", space_id="a" * 32)
        == "a" * 32
    )


def test_session_workspace_id_shares_only_for_opensandbox_per_user():
    shared = Settings(
        _env_file=None,
        sandbox_backend="opensandbox",
        sandbox_isolation="per_user",
    )
    local = Settings(
        _env_file=None,
        sandbox_backend="local",
        sandbox_isolation="per_user",
    )

    assert session_workspace_id(shared, session_id="s1") == (
        SHARED_WORKSPACE_ID
    )
    # The local backend keeps its existing per-session layout.
    assert session_workspace_id(local, session_id="s1") == "tmp_s1"
    # Explicit spaces are always separate, even in shared mode.
    assert (
        session_workspace_id(shared, session_id="s1", space_id="b" * 32)
        == "b" * 32
    )


def test_workspace_parts_maps_shared_workspace():
    from agent_platform.workspace.manager import workspace_parts

    assert workspace_parts("user-1", SHARED_WORKSPACE_ID) == (
        "user-1",
        SHARED_WORKSPACE_ID,
    )


def test_workspace_parts_maps_space_and_temporary_ids():
    from agent_platform.workspace.manager import workspace_parts

    assert workspace_parts("user-1", "a" * 32) == ("user-1", "a" * 32)
    assert workspace_parts("user-1", "tmp_" + "b" * 32) == (
        "user-1",
        DEFAULT_WORKSPACE_DIR,
        "b" * 32,
    )


def test_local_manager_file_guard_allows_user_root_and_rejects_escape(tmp_path):
    manager = SpacedLocalWorkspaceManager(basedir=str(tmp_path))
    workspace_id = "a" * 32
    workspace_root = manager.file_workspace_root("user-1", workspace_id)

    assert manager.file_root("user-1") == manager.user_root_dir("user-1")
    assert manager.file_workspace_root("user-1", workspace_id) == (
        manager.workspace_dir("user-1", workspace_id)
    )
    assert manager.is_file_path_allowed(
        "user-1", workspace_id, os.path.join(workspace_root, "notes.txt")
    )
    assert manager.is_file_path_allowed("user-1", workspace_id, "../sibling/x.txt")
    assert not manager.is_file_path_allowed(
        "user-1", workspace_id, "../../other-user/x.txt"
    )
    assert not manager.is_file_path_allowed(
        "user-1", workspace_id, str(tmp_path.parent / "outside.txt")
    )


async def test_local_manager_purge_is_a_noop(tmp_path):
    manager = SpacedLocalWorkspaceManager(basedir=str(tmp_path))
    assert await manager.purge("a" * 32) is None
