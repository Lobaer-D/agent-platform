from sqlalchemy import select

from agent_platform.app.config import Settings
from agent_platform.db.engine import create_platform_engine, create_session_factory
from agent_platform.db.models import User
from agent_platform.db.seed import init_platform_schema, seed_admin


async def test_seed_creates_single_admin(tmp_path):
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path}/t.db",
        admin_username="root",
        admin_password="secret123",
        auto_create_tables=True,
    )
    engine = create_platform_engine(settings)
    factory = create_session_factory(engine)

    await init_platform_schema(engine, settings)
    await seed_admin(factory, settings)
    await seed_admin(factory, settings)  # idempotent

    async with factory() as session:
        users = (await session.execute(select(User))).scalars().all()

    assert len(users) == 1
    assert users[0].username == "root"
    assert users[0].role == "admin"
    assert users[0].password_hash != "secret123"

    await engine.dispose()
