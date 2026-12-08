import pytest
from pydantic import ValidationError

from agent_platform.app.config import Settings


def _settings(tmp_path, **overrides):
    return Settings(
        _env_file=None,
        workspace_dir=str(tmp_path / "workspaces"),
        data_dir=str(tmp_path / "data"),
        **overrides,
    )


def test_sandbox_defaults(tmp_path):
    settings = _settings(tmp_path)

    assert settings.sandbox_backend == "local"
    assert settings.sandbox_domain == "opensandbox-server:8090"
    assert settings.sandbox_protocol == "http"
    assert settings.sandbox_api_key == ""
    assert settings.sandbox_image == "python:3.11-slim"
    assert settings.sandbox_image_digest == ""
    assert settings.sandbox_image_rollout == "new_session"
    assert settings.sandbox_mount_mode == "pvc"
    assert settings.sandbox_volume_name == "agent-platform-backend-data"
    assert settings.sandbox_volume_workspaces_subpath == "workspaces"
    assert settings.sandbox_host_workspace_root == ""
    assert settings.sandbox_timeout_seconds == 1800
    assert settings.sandbox_lifetime_seconds == 86400
    assert settings.sandbox_lazy_create is True
    assert settings.sandbox_isolation == "per_user"
    assert settings.sandbox_prewarm_enabled is True
    assert settings.sandbox_prewarm_max_concurrency == 2
    assert settings.sandbox_ttl == 3600
    assert settings.sandbox_max_running_per_user == 0
    assert settings.sandbox_max_running_global == 0
    assert settings.sandbox_create_max_concurrency == 4
    assert settings.sandbox_lease_ttl_seconds == 120
    assert settings.sandbox_lease_wait_seconds == 300
    assert settings.sandbox_gateway_port == 5600
    assert settings.sandbox_request_timeout_seconds == 600
    assert settings.sandbox_cache_volume_name == "agent-platform-sandbox-cache"
    assert settings.sandbox_cache_subpath == "users"
    assert settings.sandbox_cache_mount_path == "/root/.cache"
    assert settings.sandbox_cache_dir == "./data/sandbox-cache"
    assert settings.sandbox_host_cache_root == ""
    assert settings.sandbox_resource_cpu == ""
    assert settings.sandbox_resource_memory == ""
    assert settings.sandbox_network_default_action == ""
    assert settings.sandbox_network_allow == ""


def test_sandbox_volume_name_rejects_underscores(tmp_path):
    with pytest.raises(ValidationError):
        _settings(tmp_path, sandbox_volume_name="agent-platform_backend_data")


def test_sandbox_cache_volume_name_rejects_underscores(tmp_path):
    with pytest.raises(ValidationError):
        _settings(
            tmp_path,
            sandbox_cache_volume_name="agent-platform_sandbox_cache",
        )


def test_sandbox_backend_reads_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("SANDBOX_BACKEND", "opensandbox")
    monkeypatch.setenv("SANDBOX_IMAGE", "python:3.12-slim-bookworm")

    settings = _settings(tmp_path)

    assert settings.sandbox_backend == "opensandbox"
    assert settings.sandbox_image == "python:3.12-slim-bookworm"


def test_sandbox_isolation_reads_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("SANDBOX_ISOLATION", "per_user")

    settings = _settings(tmp_path)

    assert settings.sandbox_isolation == "per_user"


def test_sandbox_isolation_rejects_unknown_value(tmp_path):
    with pytest.raises(ValidationError):
        _settings(tmp_path, sandbox_isolation="per_host")
