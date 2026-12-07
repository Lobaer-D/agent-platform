import pytest
from pydantic import ValidationError

from agent_platform.config import Settings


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
    assert settings.sandbox_mount_mode == "pvc"
    assert settings.sandbox_volume_name == "agent-platform-backend-data"
    assert settings.sandbox_volume_workspaces_subpath == "workspaces"
    assert settings.sandbox_host_workspace_root == ""
    assert settings.sandbox_timeout_seconds == 1800
    assert settings.sandbox_ttl == 3600
    assert settings.sandbox_gateway_port == 5600
    assert settings.sandbox_request_timeout_seconds == 600


def test_sandbox_volume_name_rejects_underscores(tmp_path):
    with pytest.raises(ValidationError):
        _settings(tmp_path, sandbox_volume_name="agent-platform_backend_data")


def test_sandbox_backend_reads_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("SANDBOX_BACKEND", "opensandbox")
    monkeypatch.setenv("SANDBOX_IMAGE", "python:3.12-slim-bookworm")

    settings = _settings(tmp_path)

    assert settings.sandbox_backend == "opensandbox"
    assert settings.sandbox_image == "python:3.12-slim-bookworm"
