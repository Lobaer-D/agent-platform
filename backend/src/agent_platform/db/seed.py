import logging
import uuid

from sqlalchemy import inspect, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from sqlalchemy.ext.asyncio import async_sessionmaker

from ..app.config import Settings
from .models import PlatformBase, User

logger = logging.getLogger(__name__)

_AUDIT_TABLE = "platform_audit_logs"
_AUDIT_SESSION_COLUMN = "session_id"
_AUDIT_SESSION_INDEX = "ix_platform_audit_logs_session_id"


def _ensure_audit_session_column(connection) -> bool:
    """Add the trace column to databases created before Phase 1.

    ``create_all`` only creates missing tables; it never alters an
    existing one. Returns True when the column was added.
    """
    inspector = inspect(connection)
    if _AUDIT_TABLE not in inspector.get_table_names():
        return False
    columns = {
        column["name"] for column in inspector.get_columns(_AUDIT_TABLE)
    }
    if _AUDIT_SESSION_COLUMN in columns:
        return False
    connection.execute(
        text(
            f"ALTER TABLE {_AUDIT_TABLE} "
            f"ADD COLUMN {_AUDIT_SESSION_COLUMN} VARCHAR(64)"
        )
    )
    return True


async def init_platform_schema(engine: AsyncEngine, settings: Settings) -> None:
    if not settings.auto_create_tables:
        return
    async with engine.begin() as conn:
        await conn.run_sync(PlatformBase.metadata.create_all)
        added = await conn.run_sync(_ensure_audit_session_column)
        if added:
            logger.info(
                "added column %s.%s",
                _AUDIT_TABLE,
                _AUDIT_SESSION_COLUMN,
            )
        # ``create_all`` also skips indexes on an existing table, so
        # ensure the trace index exists for upgraded databases. The
        # statement is a no-op on fresh databases.
        await conn.execute(
            text(
                f"CREATE INDEX IF NOT EXISTS {_AUDIT_SESSION_INDEX} "
                f"ON {_AUDIT_TABLE} ({_AUDIT_SESSION_COLUMN})"
            )
        )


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
