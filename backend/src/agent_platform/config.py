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

    @property
    def cors_origin_list(self) -> list[str]:
        return [x.strip() for x in self.cors_origins.split(",") if x.strip()]
