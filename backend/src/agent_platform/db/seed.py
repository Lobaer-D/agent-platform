import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from sqlalchemy.ext.asyncio import async_sessionmaker

from ..app.config import Settings
from .models import PlatformBase, User


async def init_platform_schema(engine: AsyncEngine, settings: Settings) -> None:
    if not settings.auto_create_tables:
        return
    async with engine.begin() as conn:
        await conn.run_sync(PlatformBase.metadata.create_all)


async def seed_admin(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    async with session_factory() as session:
        existing = await session.scalar(
            select(User).where(User.username == settings.admin_username)
        )
        if existing is not None:
            return
        # Import locally to avoid a circular import at module load.
        from ..security.auth import hash_password

        session.add(
            User(
                id=uuid.uuid4().hex,
                username=settings.admin_username,
                password_hash=hash_password(settings.admin_password),
                display_name="管理员",
                role="admin",
                status="active",
            )
        )
        await session.commit()
