from agent_platform.config import Settings
from agent_platform.sandbox_workspace import PlatformOpenSandboxWorkspaceManager
from agent_platform.workspace_factory import build_workspace_manager
from agent_platform.workspace_manager import SpacedLocalWorkspaceManager


def _settings(tmp_path, **overrides):
    return Settings(
        workspace_dir=str(tmp_path / "workspaces"),
        data_dir=str(tmp_path / "data"),
        **overrides,
    )


def test_factory_returns_local_manager_by_default(tmp_path):
    manager = build_workspace_manager(_settings(tmp_path))

    assert isinstance(manager, SpacedLocalWorkspaceManager)
    assert manager._basedir == str(tmp_path / "workspaces")


def test_factory_returns_sandbox_manager(tmp_path):
    manager = build_workspace_manager(
        _settings(
            tmp_path,
            sandbox_backend="opensandbox",
            sandbox_domain="sandbox:8090",
            sandbox_image="python:3.12-slim-bookworm",
        )
    )

    assert isinstance(manager, PlatformOpenSandboxWorkspaceManager)
    assert manager._domain == "sandbox:8090"
    assert manager._image == "python:3.12-slim-bookworm"
