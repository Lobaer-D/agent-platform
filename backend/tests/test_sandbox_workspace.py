import asyncio
import re
from types import SimpleNamespace

import pytest

from agent_platform.agents.middleware import SandboxKeepaliveMiddleware

from agent_platform.workspace.sandbox.workspace import (
    MountedOpenSandboxWorkspace,
    PlatformOpenSandboxWorkspaceManager,
    mounted_cache_volume_name,
    mounted_volume_name,
    sandbox_metadata_workspace_id,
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


def test_shared_workspace_id_is_metadata_safe():
    assert sandbox_metadata_workspace_id(WORKSPACE_ID) == WORKSPACE_ID
    assert sandbox_metadata_workspace_id("tmp_session-1") == "tmp_session-1"
    # ``_shared`` starts with an underscore, which OpenSandbox rejects.
    encoded = sandbox_metadata_workspace_id("_shared")
    assert encoded == sandbox_metadata_workspace_id("_shared")
    assert encoded != "_shared"
    assert re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,61}[A-Za-z0-9]", encoded)


async def test_create_sandbox_uses_metadata_safe_workspace_id(
    monkeypatch, tmp_path
):
    workspace = MountedOpenSandboxWorkspace(
        workspace_id="_shared",
        user_id=USER_ID,
        workspace_subpath="_shared",
        volume_name="agent-platform-backend-data",
        volume_subpath=f"workspaces/{USER_ID}",
    )
    captured = {}

    async def fake_create(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr("opensandbox.Sandbox.create", fake_create)

    await workspace._create_sandbox()

    assert captured["metadata"]["agentscope.workspace.id"] == (
        sandbox_metadata_workspace_id("_shared")
    )


def test_host_volume_spec(tmp_path):
    workspace = _workspace(tmp_path, mount_mode="host")

    volume = workspace._volumes()[0]
    assert volume.mount_path == "/workspace"
    assert volume.host.path == f"/srv/workspaces/{USER_ID}"
    assert volume.sub_path is None


def test_pvc_cache_volume_spec(tmp_path):
    workspace = MountedOpenSandboxWorkspace(
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        workspace_subpath=WORKSPACE_ID,
        volume_name="agent-platform-backend-data",
        volume_subpath=f"workspaces/{USER_ID}",
        cache_volume_name="agent-platform-sandbox-cache",
        cache_subpath=f"users/{USER_ID}",
    )

    workspace_volume, cache_volume = workspace._volumes()

    assert workspace_volume.mount_path == "/workspace"
    assert cache_volume.mount_path == "/root/.cache"
    assert cache_volume.read_only is False
    assert cache_volume.pvc.claim_name == "agent-platform-sandbox-cache"
    assert cache_volume.sub_path == f"users/{USER_ID}"
    assert cache_volume.name == mounted_cache_volume_name(USER_ID, WORKSPACE_ID)


def test_host_cache_volume_spec(tmp_path):
    workspace = MountedOpenSandboxWorkspace(
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        workspace_subpath=WORKSPACE_ID,
        mount_mode="host",
        host_path=f"/srv/workspaces/{USER_ID}",
        cache_host_path=f"/srv/cache/{USER_ID}",
    )

    _, cache_volume = workspace._volumes()

    assert cache_volume.mount_path == "/root/.cache"
    assert cache_volume.host.path == f"/srv/cache/{USER_ID}"
    assert cache_volume.sub_path is None


def test_mounted_cache_volume_name_fits_server_schema():
    name = mounted_cache_volume_name(USER_ID, WORKSPACE_ID)

    assert len(name) <= 63
    assert re.fullmatch(r"[a-z0-9]([-a-z0-9]*[a-z0-9])?", name)
    assert name == mounted_cache_volume_name(USER_ID, WORKSPACE_ID)
    assert name != mounted_cache_volume_name(USER_ID, "d" * 32)


async def test_create_sandbox_passes_volumes(monkeypatch, tmp_path):
    workspace = _workspace(tmp_path)
    captured = {}

    async def fake_create(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr("opensandbox.Sandbox.create", fake_create)

    await workspace._create_sandbox()

    assert captured["volumes"] == workspace._volumes()
    assert captured["timeout"].total_seconds() == 86400
    assert (
        captured["ready_timeout"].total_seconds()
        == workspace.timeout_seconds
    )


async def test_lazy_build_does_not_initialize(monkeypatch, tmp_path):
    manager = PlatformOpenSandboxWorkspaceManager(
        workspace_root=str(tmp_path / "workspaces"),
        domain="sandbox:8090",
    )
    calls = []

    async def fake_initialize(self):
        calls.append(self.workspace_id)

    monkeypatch.setattr(
        MountedOpenSandboxWorkspace, "initialize", fake_initialize
    )

    workspace = await manager._build_and_start(
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        agent_id="agent-1",
    )

    assert calls == []
    assert workspace.is_alive is False


async def test_eager_build_initializes(monkeypatch, tmp_path):
    manager = PlatformOpenSandboxWorkspaceManager(
        workspace_root=str(tmp_path / "workspaces"),
        domain="sandbox:8090",
        lazy_create=False,
    )
    calls = []

    async def fake_initialize(self):
        calls.append(self.workspace_id)

    monkeypatch.setattr(
        MountedOpenSandboxWorkspace, "initialize", fake_initialize
    )

    await manager._build_and_start(
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        agent_id="agent-1",
    )

    assert calls == [WORKSPACE_ID]


async def test_assign_workspace_id_shared_in_per_user_mode(tmp_path):
    manager = PlatformOpenSandboxWorkspaceManager(
        workspace_root=str(tmp_path / "workspaces"),
        domain="sandbox:8090",
        per_user_shared=True,
    )

    workspace_id = await manager.assign_workspace_id(
        user_id=USER_ID,
        agent_id="agent-1",
        session_id="session-1",
    )

    assert workspace_id == "_shared"


async def test_ensure_initialized_holds_admission_slot(tmp_path):
    events = []

    class FakeAdmission:
        async def acquire(self, **kwargs):
            events.append(("acquire", kwargs))

        async def release(self, workspace_id):
            events.append(("release", workspace_id))

    workspace = MountedOpenSandboxWorkspace(
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        workspace_subpath=WORKSPACE_ID,
        admission=FakeAdmission(),
    )

    async def fake_initialize():
        events.append(("initialize", None))
        workspace.is_alive = True

    workspace.initialize = fake_initialize

    await workspace.ensure_initialized()

    assert events == [
        ("acquire", {"user_id": USER_ID, "workspace_id": WORKSPACE_ID}),
        ("initialize", None),
        ("release", WORKSPACE_ID),
    ]


async def test_ensure_initialized_propagates_quota_error(tmp_path):
    from agent_platform.workspace.sandbox.admission import SandboxQuotaExceeded

    initialized = []

    class FakeAdmission:
        async def acquire(self, **kwargs):
            raise SandboxQuotaExceeded("limit")

        async def release(self, workspace_id):
            raise AssertionError("release without acquire")

    workspace = MountedOpenSandboxWorkspace(
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        workspace_subpath=WORKSPACE_ID,
        admission=FakeAdmission(),
    )

    async def fake_initialize():
        initialized.append(True)

    workspace.initialize = fake_initialize

    with pytest.raises(SandboxQuotaExceeded):
        await workspace.ensure_initialized()
    assert initialized == []


async def test_ensure_initialized_holds_cross_replica_lease(tmp_path):
    events = []

    class FakeLease:
        async def acquire(self, workspace_id):
            events.append(("lease-acquire", workspace_id))
            return "token"

        async def release(self, workspace_id, token):
            events.append(("lease-release", workspace_id, token))

    workspace = MountedOpenSandboxWorkspace(
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        workspace_subpath=WORKSPACE_ID,
        lease=FakeLease(),
    )

    async def fake_initialize():
        events.append(("initialize",))
        workspace.is_alive = True

    workspace.initialize = fake_initialize

    await workspace.ensure_initialized()

    assert events == [
        ("lease-acquire", WORKSPACE_ID),
        ("initialize",),
        ("lease-release", WORKSPACE_ID, "token"),
    ]


async def test_ensure_initialized_releases_lease_on_failure(tmp_path):
    events = []

    class FakeLease:
        async def acquire(self, workspace_id):
            return "token"

        async def release(self, workspace_id, token):
            events.append(("release", workspace_id, token))

    workspace = MountedOpenSandboxWorkspace(
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        workspace_subpath=WORKSPACE_ID,
        lease=FakeLease(),
    )

    async def fail_initialize():
        raise RuntimeError("boom")

    workspace.initialize = fail_initialize

    with pytest.raises(RuntimeError):
        await workspace.ensure_initialized()

    assert events == [("release", WORKSPACE_ID, "token")]


async def test_schedule_prewarm_only_for_shared_per_user(tmp_path):
    manager = PlatformOpenSandboxWorkspaceManager(
        workspace_root=str(tmp_path / "workspaces"),
        domain="sandbox:8090",
        per_user_shared=True,
    )
    warmed = []

    async def fake_prewarm(user_id, agent_id, session_id):
        warmed.append((user_id, agent_id, session_id))

    manager._prewarm_shared = fake_prewarm

    manager.schedule_prewarm(
        user_id=USER_ID,
        agent_id="agent-1",
        session_id="session-1",
        workspace_id="_shared",
    )
    manager.schedule_prewarm(
        user_id=USER_ID,
        agent_id="agent-1",
        session_id="session-1",
        workspace_id="a" * 32,
    )
    await asyncio.sleep(0.01)

    assert warmed == [(USER_ID, "agent-1", "session-1")]


async def test_schedule_prewarm_disabled_for_per_session(tmp_path):
    manager = PlatformOpenSandboxWorkspaceManager(
        workspace_root=str(tmp_path / "workspaces"),
        domain="sandbox:8090",
        per_user_shared=False,
    )

    manager.schedule_prewarm(
        user_id=USER_ID,
        agent_id="agent-1",
        session_id="session-1",
        workspace_id="_shared",
    )

    assert manager._prewarm_tasks == set()


async def test_prewarm_shared_initializes_and_swallows_errors(
    tmp_path, monkeypatch
):
    manager = PlatformOpenSandboxWorkspaceManager(
        workspace_root=str(tmp_path / "workspaces"),
        domain="sandbox:8090",
        per_user_shared=True,
    )
    calls = []

    class FakeWorkspace:
        async def ensure_initialized(self):
            calls.append("init")

    async def fake_get_workspace(*args):
        return FakeWorkspace()

    monkeypatch.setattr(manager, "get_workspace", fake_get_workspace)
    await manager._prewarm_shared(USER_ID, "agent-1", "session-1")
    assert calls == ["init"]

    async def broken_get_workspace(*args):
        raise RuntimeError("sandbox down")

    monkeypatch.setattr(manager, "get_workspace", broken_get_workspace)
    # A failed warm must not surface; the first chat retries lazily.
    await manager._prewarm_shared(USER_ID, "agent-1", "session-1")


def _rollout_manager(tmp_path, **kwargs):
    return PlatformOpenSandboxWorkspaceManager(
        workspace_root=str(tmp_path / "workspaces"),
        domain="sandbox:8090",
        image="image:new",
        image_digest="digest-new",
        **kwargs,
    )


def _assignment_row(image="image:old", digest="digest-old", session="s1"):
    return SimpleNamespace(
        image=image,
        image_digest=digest,
        session_id=session,
    )


def test_rollout_required_respects_policy(tmp_path):
    manager = _rollout_manager(tmp_path)

    assert manager._rollout_required(None, "s1") is False
    assert (
        manager._rollout_required(
            _assignment_row("image:new", "digest-new"), "s1"
        )
        is False
    )
    assert manager._rollout_required(_assignment_row(), "s1") is False
    assert manager._rollout_required(_assignment_row(), "s2") is True

    next_turn = _rollout_manager(tmp_path, image_rollout="next_turn")
    assert next_turn._rollout_required(_assignment_row(), "s1") is True

    manual = _rollout_manager(tmp_path, image_rollout="manual")
    assert manual._rollout_required(_assignment_row(), "s2") is False


def test_rollout_compares_digest_when_configured(tmp_path):
    manager = _rollout_manager(tmp_path)

    # Same tag but a changed digest is stale.
    assert (
        manager._rollout_required(
            _assignment_row("image:new", "digest-old"), "s2"
        )
        is True
    )
    # Without a configured digest only the tag is compared.
    tag_only = PlatformOpenSandboxWorkspaceManager(
        workspace_root=str(tmp_path / "workspaces"),
        domain="sandbox:8090",
        image="image:new",
    )
    assert (
        tag_only._rollout_required(
            _assignment_row("image:new", "whatever"), "s2"
        )
        is False
    )


async def test_maybe_roll_image_purges_stale_workspace(
    tmp_path, monkeypatch
):
    manager = _rollout_manager(tmp_path)
    purged = []

    class FakeStore:
        async def get(self, workspace_id):
            return _assignment_row()

    async def fake_purge(workspace_id):
        purged.append(workspace_id)

    manager.set_assignment_store(FakeStore())
    monkeypatch.setattr(manager, "purge", fake_purge)

    await manager._maybe_roll_image(USER_ID, "agent-1", "s2", WORKSPACE_ID)
    # Same session: ``new_session`` leaves it alone.
    await manager._maybe_roll_image(USER_ID, "agent-1", "s1", WORKSPACE_ID)

    assert purged == [WORKSPACE_ID]


async def test_deleted_temp_session_cleans_without_creating(
    tmp_path, monkeypatch
):
    manager = PlatformOpenSandboxWorkspaceManager(
        workspace_root=str(tmp_path / "workspaces"),
        domain="sandbox:8090",
    )

    class FakeStorage:
        async def get_session(self, user_id, agent_id, session_id):
            return None

    manager._storage = FakeStorage()
    purged = []

    async def fake_purge(workspace_id):
        purged.append(workspace_id)

    monkeypatch.setattr(manager, "purge", fake_purge)
    workspace_id = "tmp_session-1"
    root = tmp_path / "workspaces" / USER_ID / "_default" / "session-1"
    root.mkdir(parents=True)
    (root / "keep.txt").write_text("x", encoding="utf-8")

    workspace = await manager.get_workspace(
        USER_ID, "agent-1", "session-1", workspace_id
    )

    assert workspace.is_alive is False
    assert not root.exists()
    assert purged == [workspace_id]


async def test_lazy_backend_provisions_on_first_io(tmp_path):
    workspace = _workspace(tmp_path)
    calls = []

    async def fake_ensure():
        calls.append("init")
        workspace.is_alive = True
        workspace._backend = SimpleNamespace(
            exec_shell=fake_exec_shell,
            read_file=fake_read_file,
            write_file=fake_write_file,
        )

    async def fake_exec_shell(command, cwd=None, timeout=None):
        return SimpleNamespace(exit_code=0, stdout=b"", stderr=b"")

    async def fake_read_file(path):
        return b"data"

    async def fake_write_file(path, data):
        return None

    workspace.ensure_initialized = fake_ensure

    backend = workspace.get_backend()
    assert calls == []

    await backend.exec_shell(["true"])
    assert calls == ["init"]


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


async def test_build_and_start_passes_cache_volume(monkeypatch, tmp_path):
    manager = PlatformOpenSandboxWorkspaceManager(
        workspace_root=str(tmp_path / "workspaces"),
        domain="sandbox:8090",
        cache_volume_name="agent-platform-sandbox-cache",
        cache_subpath="users",
        cache_mount_path="/root/.cache",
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

    assert workspace.cache_volume_name == "agent-platform-sandbox-cache"
    assert workspace.cache_subpath == f"users/{USER_ID}"
    assert workspace.cache_mount_path == "/root/.cache"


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


async def test_get_workspace_invokes_preparer(tmp_path, monkeypatch):
    manager = PlatformOpenSandboxWorkspaceManager(
        workspace_root=str(tmp_path / "workspaces"),
        domain="sandbox:8090",
    )
    built = SimpleNamespace(workdir=f"/workspace/{WORKSPACE_ID}")

    async def fake_build_and_start(**kwargs):
        return built

    monkeypatch.setattr(manager, "_build_and_start", fake_build_and_start)

    calls = []

    class FakePreparer:
        async def ensure(self, user_id, agent_id, session_id, workspace):
            calls.append((user_id, agent_id, session_id, workspace))

    manager.set_workspace_preparer(FakePreparer())

    result = await manager.get_workspace(
        USER_ID, "agent-1", "session-1", WORKSPACE_ID
    )

    assert result is built
    assert calls == [(USER_ID, "agent-1", "session-1", built)]


async def test_keepalive_middleware_touches_during_reply():
    touches = []

    class FakeManager:
        _ttl = 3600.0

        async def touch(self, workspace_id):
            touches.append(workspace_id)

    class FakeWorkspace:
        workspace_id = "workspace-1"

    middleware = SandboxKeepaliveMiddleware(
        FakeManager(),
        FakeWorkspace(),
    )
    middleware._interval = 0.01

    async def next_handler(**kwargs):
        await asyncio.sleep(0.05)
        yield "done"

    items = [
        item
        async for item in middleware.on_reply(
            None,
            {},
            next_handler,
        )
    ]

    assert items == ["done"]
    assert touches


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


async def test_purge_clears_assignment_row(monkeypatch, tmp_path):
    manager = PlatformOpenSandboxWorkspaceManager(
        workspace_root=str(tmp_path),
        domain="sandbox:8090",
    )
    events = []

    class FakeStore:
        async def delete(self, workspace_id):
            events.append(("delete", workspace_id))

        async def set_state(self, workspace_id, state, **kwargs):
            events.append((state, workspace_id))

    class FakeSandboxManager:
        async def list_sandbox_infos(self, sandbox_filter):
            return SimpleNamespace(sandbox_infos=[])

        async def close(self):
            return None

    async def fake_create(connection_config=None):
        return FakeSandboxManager()

    monkeypatch.setattr("opensandbox.SandboxManager.create", fake_create)
    manager.set_assignment_store(FakeStore())

    await manager.purge(WORKSPACE_ID)

    assert events == [("delete", WORKSPACE_ID)]


async def test_purge_marks_assignment_failed_on_kill_error(
    monkeypatch, tmp_path
):
    manager = PlatformOpenSandboxWorkspaceManager(
        workspace_root=str(tmp_path),
        domain="sandbox:8090",
    )
    events = []

    class FakeStore:
        async def delete(self, workspace_id):
            events.append(("delete", workspace_id))

        async def set_state(self, workspace_id, state, **kwargs):
            events.append((state, workspace_id))

    class FakeSandboxManager:
        async def list_sandbox_infos(self, sandbox_filter):
            return SimpleNamespace(
                sandbox_infos=[SimpleNamespace(id="sandbox-1")]
            )

        async def kill_sandbox(self, sandbox_id):
            raise RuntimeError("boom")

        async def close(self):
            return None

    async def fake_create(connection_config=None):
        return FakeSandboxManager()

    monkeypatch.setattr("opensandbox.SandboxManager.create", fake_create)
    manager.set_assignment_store(FakeStore())

    await manager.purge(WORKSPACE_ID)

    assert events == [("failed", WORKSPACE_ID)]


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
