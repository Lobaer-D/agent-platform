"""WeKnora-style hybrid runtime (``SANDBOX_RUNTIME_MODE=hybrid``)."""

from types import SimpleNamespace

from agent_platform.app.config import Settings
from agent_platform.workspace import preparation
from agent_platform.workspace.factory import build_workspace_manager
from agent_platform.workspace.sandbox.hybrid import (
    HybridOpenSandboxWorkspace,
    LazySandboxBackend,
)
from agent_platform.workspace.sandbox.workspace import (
    MountedOpenSandboxWorkspace,
    PlatformOpenSandboxWorkspaceManager,
)

WORKSPACE_ID = "a" * 32
USER_ID = "b" * 32


def _manager(tmp_path, **kwargs):
    return PlatformOpenSandboxWorkspaceManager(
        workspace_root=str(tmp_path / "workspaces"),
        domain="sandbox:8090",
        runtime_mode="hybrid",
        **kwargs,
    )


def test_factory_passes_runtime_mode(tmp_path):
    manager = build_workspace_manager(
        Settings(
            workspace_dir=str(tmp_path / "workspaces"),
            data_dir=str(tmp_path / "data"),
            sandbox_backend="opensandbox",
            sandbox_runtime_mode="hybrid",
        )
    )

    assert manager._runtime_mode == "hybrid"


async def test_hybrid_supports_host_mount(tmp_path):
    host_root = "/srv/agent-platform-data/workspaces"
    manager = _manager(
        tmp_path,
        mount_mode="host",
        host_workspace_root=host_root,
    )

    workspace = await manager._build_and_start(
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        agent_id="agent-1",
    )

    sandbox = workspace._sandbox_workspace
    # The sandbox bind-mounts the remote host path at the backend's own
    # absolute path, so Read/Write/Bash need no path translation.
    assert sandbox.mount_mode == "host"
    assert sandbox.host_path == f"{host_root}/{USER_ID}"
    assert sandbox.mount_path == manager.user_root_dir(USER_ID)
    assert sandbox.workdir == manager.workspace_dir(USER_ID, WORKSPACE_ID)
    assert sandbox.find_metadata == {
        "agent_platform.runtime_mode": "hybrid",
        "agent_platform.mount_mode": "host",
    }
    # Still cold until the first sandboxed tool call.
    assert workspace.sandbox_id is None


async def test_hybrid_build_stays_cold_but_initializes_locally(tmp_path):
    manager = _manager(tmp_path)

    workspace = await manager._build_and_start(
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        agent_id="agent-1",
    )

    assert isinstance(workspace, HybridOpenSandboxWorkspace)
    # Local MCP/skill state is ready for the first turn.
    assert workspace.is_alive is True
    # No sandbox was created.
    assert workspace.sandbox_id is None
    assert workspace.is_sandbox_ready is False
    # Path parity between backend and sandbox.
    sandbox = workspace._sandbox_workspace
    assert sandbox.workdir == manager.workspace_dir(USER_ID, WORKSPACE_ID)
    assert sandbox.mount_path == manager.user_root_dir(USER_ID)
    assert sandbox.volume_subpath == f"workspaces/{USER_ID}"
    assert sandbox.find_metadata == {
        "agent_platform.runtime_mode": "hybrid",
        "agent_platform.mount_mode": "pvc",
    }


async def test_hybrid_tools_bind_to_lazy_sandbox_backend(tmp_path):
    manager = _manager(tmp_path)
    workspace = await manager._build_and_start(
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        agent_id="agent-1",
    )

    tools = await workspace.list_tools()

    assert [tool.name for tool in tools] == [
        "Bash",
        "Edit",
        "Glob",
        "Grep",
        "Read",
        "Write",
    ]
    assert all(
        tool._backend is workspace._sandbox_backend for tool in tools
    )
    assert isinstance(workspace._sandbox_backend, LazySandboxBackend)
    # File-browsing APIs keep using the local backend.
    assert type(workspace.get_backend()).__name__ == "LocalBackend"


async def test_first_tool_io_provisions_sandbox(tmp_path):
    manager = _manager(tmp_path)
    workspace = await manager._build_and_start(
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        agent_id="agent-1",
    )
    calls = []

    async def fake_ensure():
        calls.append("ensure")
        workspace._sandbox_workspace._sandbox = SimpleNamespace(id="sb-1")
        workspace._sandbox_workspace._backend = SimpleNamespace(
            exec_shell=fake_exec,
            read_file=fake_read,
            write_file=fake_write,
        )

    async def fake_exec(command, *, cwd=None, timeout=None):
        calls.append(("exec", command, cwd))
        return SimpleNamespace(exit_code=0)

    async def fake_read(path):
        return b"data"

    async def fake_write(path, data):
        calls.append(("write", path))

    workspace._sandbox_workspace.ensure_sandbox = fake_ensure

    await workspace._sandbox_backend.exec_shell(
        ["echo", "hi"],
        cwd=workspace.workdir,
    )
    assert calls == [
        "ensure",
        ("exec", ["echo", "hi"], workspace.workdir),
    ]
    assert workspace.sandbox_id == "sb-1"


async def test_preparer_applies_local_first_preset_without_sandbox(
    monkeypatch, tmp_path
):
    calls = []
    initialized = []

    async def fake_apply(**kwargs):
        calls.append(kwargs)
        return []

    monkeypatch.setattr(preparation, "apply_preset", fake_apply)
    monkeypatch.setattr(
        preparation,
        "load_preset",
        lambda row: SimpleNamespace(mcps=[object()], skills=[object()]),
    )

    class FakeDb:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def scalar(self, stmt):
            return SimpleNamespace(owner_id="owner")

        async def get(self, model, key):
            return None

    preparer = preparation.WorkspacePreparer(
        session_factory=lambda: FakeDb(),
        app_state=SimpleNamespace(
            storage=SimpleNamespace(
                get_session=lambda *args: _async_value(object())
            ),
            workspace_service=object(),
            skill_hubs={},
        ),
        settings=SimpleNamespace(data_dir=str(tmp_path)),
    )

    class LocalFirstWorkspace:
        local_first = True

        async def ensure_initialized(self):
            initialized.append(True)

    workspace = LocalFirstWorkspace()
    await preparer.ensure("user", "agent", "session", workspace)

    assert initialized == []
    assert len(calls) == 1


async def _async_value(value):
    return value


def test_hybrid_prewarm_is_disabled(tmp_path):
    manager = _manager(
        tmp_path,
        per_user_shared=True,
        prewarm_enabled=True,
    )

    manager.schedule_prewarm(
        user_id=USER_ID,
        agent_id="agent-1",
        session_id="session-1",
        workspace_id="_shared",
    )

    assert manager._prewarm_tasks == set()


def test_hybrid_file_apis_use_local_paths(tmp_path):
    manager = _manager(tmp_path)

    root = manager.file_root(USER_ID)
    workspace_root = manager.file_workspace_root(USER_ID, WORKSPACE_ID)

    assert root == manager.user_root_dir(USER_ID)
    assert workspace_root == manager.workspace_dir(USER_ID, WORKSPACE_ID)
    assert manager.is_file_path_allowed(
        USER_ID,
        WORKSPACE_ID,
        workspace_root + "/notes.txt",
    )
    assert not manager.is_file_path_allowed(
        USER_ID,
        WORKSPACE_ID,
        str(tmp_path / "outside.txt"),
    )


async def test_hybrid_eager_build_provisions_bare_sandbox(
    tmp_path, monkeypatch
):
    manager = _manager(tmp_path, lazy_create=False)
    ensured = []

    async def fake_ensure_sandbox(self):
        ensured.append(self.workspace_id)

    monkeypatch.setattr(
        MountedOpenSandboxWorkspace,
        "ensure_sandbox",
        fake_ensure_sandbox,
    )

    workspace = await manager._build_and_start(
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        agent_id="agent-1",
    )

    assert isinstance(workspace, HybridOpenSandboxWorkspace)
    assert ensured == [WORKSPACE_ID]


async def test_hybrid_close_pauses_provider(tmp_path, monkeypatch):
    manager = _manager(tmp_path)
    workspace = await manager._build_and_start(
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        agent_id="agent-1",
    )
    closed = []

    async def fake_close():
        closed.append(True)

    workspace._sandbox_workspace.close = fake_close

    await workspace.close()

    assert closed == [True]
    assert workspace.is_alive is False
