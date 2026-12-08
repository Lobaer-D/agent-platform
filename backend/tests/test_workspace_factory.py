from agent_platform.app.config import Settings
from agent_platform.workspace.sandbox.workspace import PlatformOpenSandboxWorkspaceManager
from agent_platform.workspace.factory import (
    build_workspace_manager,
    sandbox_network_policy,
    sandbox_resource,
)
from agent_platform.workspace.manager import SpacedLocalWorkspaceManager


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


def test_lease_is_only_created_with_redis(tmp_path):
    assert not hasattr(build_workspace_manager(_settings(tmp_path)), "_lease")

    manager = build_workspace_manager(
        _settings(
            tmp_path,
            sandbox_backend="opensandbox",
            redis_url="redis://localhost:6379/0",
        )
    )

    assert manager._lease is not None


def test_resource_limits_are_optional(tmp_path):
    settings = _settings(tmp_path)

    assert sandbox_resource(settings) is None

    settings = _settings(
        tmp_path,
        sandbox_resource_cpu="2",
        sandbox_resource_memory="2Gi",
    )
    assert sandbox_resource(settings) == {"cpu": "2", "memory": "2Gi"}


def test_network_policy_is_optional(tmp_path):
    assert sandbox_network_policy(_settings(tmp_path)) is None


def test_network_policy_denies_by_default_with_allow_list(tmp_path):
    settings = _settings(
        tmp_path,
        sandbox_network_allow="pypi.org, *.npmjs.org",
    )

    policy = sandbox_network_policy(settings)

    assert policy.default_action == "deny"
    assert [rule.target for rule in policy.egress] == [
        "pypi.org",
        "*.npmjs.org",
    ]
    assert all(rule.action == "allow" for rule in policy.egress)


def test_network_policy_honours_explicit_action(tmp_path):
    settings = _settings(
        tmp_path,
        sandbox_network_default_action="allow",
    )

    policy = sandbox_network_policy(settings)

    assert policy.default_action == "allow"
    assert policy.egress is None
