from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "sqlite+aiosqlite:///./data/platform.db"
    jwt_secret: str = "dev-secret-change-me"
    jwt_expire_minutes: int = 10080
    admin_username: str = "admin"
    admin_password: str = "admin123"
    auto_create_tables: bool = True
    workspace_dir: str = "./data/workspaces"
    data_dir: str = "./data"
    redis_url: str = ""
    cors_origins: str = "http://localhost:5173,http://localhost:5174"
    user_web_dist: str = ""
    admin_web_dist: str = ""
    conversation_archive_retention_days: int = Field(default=90, ge=0)
    conversation_archive_purge_interval_seconds: int = Field(
        default=86400, ge=1
    )
    conversation_archive_purge_batch_size: int = Field(default=500, ge=1)

    sandbox_backend: Literal["local", "opensandbox"] = "local"
    sandbox_domain: str = "opensandbox-server:8090"
    sandbox_protocol: Literal["http", "https"] = "http"
    sandbox_api_key: str = ""
    sandbox_image: str = "python:3.11-slim"
    # Optional immutable identifier (e.g. a registry digest) recorded
    # with each sandbox. Bump it when the tag's content changes.
    sandbox_image_digest: str = ""
    # When a workspace's recorded image/digest differs from the
    # configured one: ``manual`` never rebuilds, ``new_session``
    # rebuilds when a new session binds, ``next_turn`` rebuilds on the
    # next workspace resolution even if cached.
    sandbox_image_rollout: Literal[
        "manual", "new_session", "next_turn"
    ] = "new_session"
    sandbox_mount_mode: Literal["pvc", "host"] = "pvc"
    sandbox_volume_name: str = Field(
        default="agent-platform-backend-data",
        pattern=r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$",
    )
    sandbox_volume_workspaces_subpath: str = "workspaces"
    sandbox_host_workspace_root: str = ""
    # Ready/connect/resume ceiling. This is *not* the sandbox lifetime:
    # OpenSandbox's create ``timeout`` is the maximum lifetime and must
    # stay well above the idle TTL.
    sandbox_timeout_seconds: int = 1800
    sandbox_lifetime_seconds: int = 86400
    # Create the sandbox on the first real sandbox operation instead of
    # the first workspace lookup. Presets that need MCP/skill metadata
    # still initialize eagerly (the tool list must come from the sandbox).
    sandbox_lazy_create: bool = True
    # Workspace runtime model.
    # ``full``: MCP, skills and builtin tools all live in the sandbox
    #   (the current default).
    # ``hybrid``: MCP/skills are local to the backend and the sandbox
    #   only provides shell/file execution. The sandbox is created on
    #   the first builtin tool call, so a chat-only turn never pays the
    #   provisioning cost. Requires ``sandbox_mount_mode=pvc`` and a
    #   shared volume whose paths match the backend's workspace root.
    sandbox_runtime_mode: Literal["full", "hybrid"] = "full"
    # per_session: every temporary session gets its own workspace and
    # sandbox. per_user: all temporary sessions of a user share one
    # workspace/sandbox (explicit "spaces" stay separate). Only the
    # opensandbox backend honours this; the local backend keeps one
    # directory per session.
    sandbox_isolation: Literal["per_session", "per_user"] = "per_user"
    # Warm the shared sandbox in the background when a session is
    # created. Only effective with ``sandbox_isolation=per_user`` and
    # the opensandbox backend: anonymous pre-warming is impossible
    # because the sandbox mounts a per-user volume at create time.
    sandbox_prewarm_enabled: bool = True
    # Ceiling on concurrent prewarm builds so a burst of new sessions
    # queues instead of stampeding OpenSandbox.
    sandbox_prewarm_max_concurrency: int = 2
    sandbox_ttl: float = 3600
    # Admission control. 0 means unlimited. Counts come from
    # ``platform_sandbox_assignments`` (creating + running).
    sandbox_max_running_per_user: int = 0
    sandbox_max_running_global: int = 0
    # Ceiling on simultaneous container/sandbox creations.
    sandbox_create_max_concurrency: int = 4
    # Cross-replica creation lease (Redis). Only used when redis_url is
    # set; a Redis outage or wait timeout falls back to lock-free
    # creation instead of failing the turn.
    sandbox_lease_ttl_seconds: int = 120
    sandbox_lease_wait_seconds: int = 300
    # Background reconciliation for temporary workspaces/sandboxes left
    # behind by crashes or failed deletes. Only ``tmp_*`` entries are
    # touched, and only after the retention window.
    sandbox_reaper_enabled: bool = True
    sandbox_reaper_interval_seconds: int = 3600
    sandbox_reaper_retention_seconds: int = 7 * 86400
    sandbox_reaper_dry_run: bool = False
    sandbox_gateway_port: int = 5600
    sandbox_request_timeout_seconds: float = 600
    # Shared sandbox cache (npm/pip/uv) mounted at cache_mount_path.
    # A per-user subpath keeps one user's cache out of another's.
    sandbox_cache_volume_name: str = Field(
        default="agent-platform-sandbox-cache",
        pattern=r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$",
    )
    sandbox_cache_subpath: str = "users"
    sandbox_cache_mount_path: str = "/root/.cache"
    # Where the backend sees the same cache volume; used to create the
    # per-user subdirectory before the sandbox mounts it.
    sandbox_cache_dir: str = "./data/sandbox-cache"
    sandbox_host_cache_root: str = ""
    # Creation-time resource limits. Empty leaves the provider default.
    # Examples: cpu="2" or "2000m", memory="2Gi".
    sandbox_resource_cpu: str = ""
    sandbox_resource_memory: str = ""
    # Creation-time egress policy. Empty action and no allow-list means
    # no policy is sent (provider default). Setting either builds a
    # NetworkPolicy: entries in the allow-list become allow rules, and
    # the default action denies everything else.
    sandbox_network_default_action: Literal["", "allow", "deny"] = ""
    sandbox_network_allow: str = ""

    # Optional Langfuse export for admin conversation tracing.
    langfuse_enabled: bool = False
    langfuse_host: str = "http://langfuse-web:3000"
    langfuse_public_url: str = ""
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_project_id: str = ""
    langfuse_trace_url_template: str = ""
    langfuse_environment: str = "production"

    @property
    def cors_origin_list(self) -> list[str]:
        return [x.strip() for x in self.cors_origins.split(",") if x.strip()]
