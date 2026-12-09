import pytest
from asgi_lifespan import LifespanManager
from httpx import ASGITransport, AsyncClient

from agent_platform.app.config import Settings
from agent_platform.app.runtime import build_app


@pytest.fixture
async def app(tmp_path):
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path}/platform.db",
        workspace_dir=str(tmp_path / "workspaces"),
        data_dir=str(tmp_path / "data"),
        jwt_secret="test-secret",
        admin_username="admin",
        admin_password="admin123",
        cors_origins="http://localhost:5173",
        redis_url="",
        langfuse_enabled=False,
    )
    application = build_app(settings)
    async with LifespanManager(application):
        yield application


@pytest.fixture
async def client(app):
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as c:
        yield c
