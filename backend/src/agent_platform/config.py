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

    sandbox_backend: Literal["local", "opensandbox"] = "local"
    sandbox_domain: str = "opensandbox-server:8090"
    sandbox_protocol: Literal["http", "https"] = "http"
    sandbox_api_key: str = ""
    sandbox_image: str = "python:3.11-slim"
    sandbox_mount_mode: Literal["pvc", "host"] = "pvc"
    sandbox_volume_name: str = Field(
        default="agent-platform-backend-data",
        pattern=r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$",
    )
    sandbox_volume_workspaces_subpath: str = "workspaces"
    sandbox_host_workspace_root: str = ""
    sandbox_timeout_seconds: int = 1800
    sandbox_ttl: float = 3600
    sandbox_gateway_port: int = 5600
    sandbox_request_timeout_seconds: float = 600

    @property
    def cors_origin_list(self) -> list[str]:
        return [x.strip() for x in self.cors_origins.split(",") if x.strip()]
