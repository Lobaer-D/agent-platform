import re
from types import SimpleNamespace

import pytest

from agent_platform.sandbox_workspace import (
    MountedOpenSandboxWorkspace,
    PlatformOpenSandboxWorkspaceManager,
    mounted_volume_name,
)

WORKSPACE_ID = "a" * 32
USER_ID = "b" * 32


def _workspace(tmp_path, mount_mode="pvc"):
    return MountedOpenSandboxWorkspace(
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        workspace_subpath=WORKSPACE_ID,
        mount_mode=mount_mode,
        volume_name="agent-platform-backend-data",
        volume_subpath=f"workspaces/{USER_ID}",
        host_path=f"/srv/workspaces/{USER_ID}",
    )


def test_pvc_volume_spec_and_workdir(tmp_path):
    workspace = _workspace(tmp_path)

    assert workspace.workdir == f"/workspace/{WORKSPACE_ID}"

    volume = workspace._volumes()[0]
    assert volume.mount_path == "/workspace"
    assert volume.read_only is False
    assert volume.pvc.claim_name == "agent-platform-backend-data"
    assert volume.sub_path == f"workspaces/{USER_ID}"


def test_mounted_volume_name_fits_server_schema():
    name = mounted_volume_name(USER_ID, WORKSPACE_ID)

    assert len(name) <= 63
    assert re.fullmatch(r"[a-z0-9]([-a-z0-9]*[a-z0-9])?", name)
    assert name == mounted_volume_name(USER_ID, WORKSPACE_ID)
    assert name != mounted_volume_name(USER_ID, "d" * 32)


def test_host_volume_spec(tmp_path):
    workspace = _workspace(tmp_path, mount_mode="host")

    volume = workspace._volumes()[0]
    assert volume.mount_path == "/workspace"
    assert volume.host.path == f"/srv/workspaces/{USER_ID}"
    assert volume.sub_path is None


async def test_create_sandbox_passes_volumes(monkeypatch, tmp_path):
    workspace = _workspace(tmp_path)
    captured = {}

    async def fake_create(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr("opensandbox.Sandbox.create", fake_create)

    await workspace._create_sandbox()

    assert captured["volumes"] == workspace._volumes()


async def test_build_and_start_uses_space_subpath(monkeypatch, tmp_path):
    manager = PlatformOpenSandboxWorkspaceManager(
        workspace_root=str(tmp_path / "workspaces"),
        domain="sandbox:8090",
    )

    async def fake_initialize(self):
        return None

    monkeypatch.setattr(
        MountedOpenSandboxWorkspace, "initialize", fake_initialize
    )

    workspace = await manager._build_and_start(
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        agent_id="agent-1",
    )

    assert workspace.workdir == f"/workspace/{WORKSPACE_ID}"
    assert workspace.volume_subpath == f"workspaces/{USER_ID}"
    assert workspace.host_path == ""


async def test_build_and_start_empty_workspaces_subpath(monkeypatch, tmp_path):
    manager = PlatformOpenSandboxWorkspaceManager(
        workspace_root=str(tmp_path / "workspaces"),
        domain="sandbox:8090",
        volume_workspaces_subpath="",
    )

    async def fake_initialize(self):
        return None

    monkeypatch.setattr(
        MountedOpenSandboxWorkspace, "initialize", fake_initialize
    )

    workspace = await manager._build_and_start(
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        agent_id="agent-1",
    )

    assert workspace.volume_subpath == USER_ID


async def test_build_and_start_temp_workspace_uses_default_dir(
    monkeypatch, tmp_path
):
    manager = PlatformOpenSandboxWorkspaceManager(
        workspace_root=str(tmp_path / "workspaces"),
        domain="sandbox:8090",
    )

    async def fake_initialize(self):
        return None

    monkeypatch.setattr(
        MountedOpenSandboxWorkspace, "initialize", fake_initialize
    )

    workspace = await manager._build_and_start(
        workspace_id="tmp_session-1",
        user_id=USER_ID,
        agent_id="agent-1",
    )

    assert workspace.workdir == "/workspace/_default/session-1"


async def test_get_workspace_creates_backend_dirs(tmp_path, monkeypatch):
    manager = PlatformOpenSandboxWorkspaceManager(
        workspace_root=str(tmp_path / "workspaces"),
        domain="sandbox:8090",
    )
    built = SimpleNamespace(workdir=f"/workspace/{WORKSPACE_ID}")

    async def fake_build_and_start(**kwargs):
        return built

    monkeypatch.setattr(manager, "_build_and_start", fake_build_and_start)

    result = await manager.get_workspace(
        USER_ID, "agent-1", "session-1", WORKSPACE_ID
    )

    assert result is built
    assert (tmp_path / "workspaces" / USER_ID / WORKSPACE_ID).is_dir()


def test_sandbox_file_guard(tmp_path):
    manager = PlatformOpenSandboxWorkspaceManager(
        workspace_root=str(tmp_path),
        domain="sandbox:8090",
    )

    assert manager.file_root(USER_ID) == "/workspace"
    assert manager.file_workspace_root(USER_ID, WORKSPACE_ID) == (
        f"/workspace/{WORKSPACE_ID}"
    )
    assert manager.file_workspace_root(USER_ID, "tmp_session-1") == (
        "/workspace/_default/session-1"
    )
    assert manager.is_file_path_allowed(USER_ID, WORKSPACE_ID, "/workspace")
    assert not manager.is_file_path_allowed(
        USER_ID, WORKSPACE_ID, "/workspace/x\x00y"
    )
    assert manager.is_file_path_allowed(
        USER_ID, WORKSPACE_ID, f"/workspace/{WORKSPACE_ID}/x.txt"
    )
    assert manager.is_file_path_allowed(USER_ID, WORKSPACE_ID, "../sibling/x.txt")
    assert not manager.is_file_path_allowed(
        USER_ID, WORKSPACE_ID, "/etc/passwd"
    )
    assert not manager.is_file_path_allowed(
        USER_ID, WORKSPACE_ID, "../../../../etc/passwd"
    )
    assert not manager.is_file_path_allowed(
        USER_ID, WORKSPACE_ID, "/workspace-evil/x.txt"
    )


async def test_purge_kills_matching_sandboxes(monkeypatch, tmp_path):
    manager = PlatformOpenSandboxWorkspaceManager(
        workspace_root=str(tmp_path),
        domain="sandbox:8090",
    )
    killed = []

    class FakeSandboxManager:
        async def list_sandbox_infos(self, sandbox_filter):
            assert sandbox_filter.metadata == {
                "agentscope.workspace.id": WORKSPACE_ID
            }
            return SimpleNamespace(
                sandbox_infos=[
                    SimpleNamespace(id="sandbox-1"),
                    SimpleNamespace(id="sandbox-2"),
                ]
            )

        async def kill_sandbox(self, sandbox_id):
            killed.append(sandbox_id)

        async def close(self):
            return None

    async def fake_create(connection_config=None):
        return FakeSandboxManager()

    monkeypatch.setattr("opensandbox.SandboxManager.create", fake_create)

    await manager.purge(WORKSPACE_ID)

    assert killed == ["sandbox-1", "sandbox-2"]


async def test_purge_continues_after_single_kill_failure(monkeypatch, tmp_path):
    manager = PlatformOpenSandboxWorkspaceManager(
        workspace_root=str(tmp_path),
        domain="sandbox:8090",
    )
    killed = []

    class FakeSandboxManager:
        async def list_sandbox_infos(self, sandbox_filter):
            return SimpleNamespace(
                sandbox_infos=[
                    SimpleNamespace(id="sandbox-1"),
                    SimpleNamespace(id="sandbox-2"),
                ]
            )

        async def kill_sandbox(self, sandbox_id):
            if sandbox_id == "sandbox-1":
                raise RuntimeError("boom")
            killed.append(sandbox_id)

        async def close(self):
            return None

    async def fake_create(connection_config=None):
        return FakeSandboxManager()

    monkeypatch.setattr("opensandbox.SandboxManager.create", fake_create)

    await manager.purge(WORKSPACE_ID)

    assert killed == ["sandbox-2"]


def test_host_mode_requires_host_root(tmp_path):
    with pytest.raises(ValueError):
        PlatformOpenSandboxWorkspaceManager(
            workspace_root=str(tmp_path),
            domain="sandbox:8090",
            mount_mode="host",
            host_workspace_root="",
        )
