"""Schema upgrades for databases created before conversation tracing."""

from sqlalchemy import inspect, text

from agent_platform.app.config import Settings
from agent_platform.db.engine import (
    create_platform_engine,
    create_session_factory,
)
from agent_platform.db.models import AuditLog
from agent_platform.db.seed import init_platform_schema

# Exact pre-branch shape: no ``session_id`` column or index.
_LEGACY_AUDIT_DDL = """
CREATE TABLE platform_audit_logs (
    id VARCHAR(32) NOT NULL PRIMARY KEY,
    user_id VARCHAR(32),
    username_snapshot VARCHAR(64),
    action VARCHAR(64),
    resource_type VARCHAR(32),
    resource_id VARCHAR(255),
    detail JSON,
    ip VARCHAR(64),
    created_at DATETIME
)
"""


async def _audit_columns_and_indexes(engine):
    async with engine.connect() as conn:
        columns = await conn.run_sync(
            lambda sync_conn: {
                column["name"]
                for column in inspect(sync_conn).get_columns(
                    "platform_audit_logs"
                )
            }
        )
        indexes = await conn.run_sync(
            lambda sync_conn: {
                index["name"]
                for index in inspect(sync_conn).get_indexes(
                    "platform_audit_logs"
                )
            }
        )
    return columns, indexes


async def test_init_platform_schema_upgrades_legacy_audit_table(tmp_path):
    url = f"sqlite+aiosqlite:///{tmp_path}/legacy.db"
    engine = create_platform_engine(Settings(database_url=url))
    async with engine.begin() as conn:
        await conn.execute(text(_LEGACY_AUDIT_DDL))

    settings = Settings(database_url=url)
    await init_platform_schema(engine, settings)

    columns, indexes = await _audit_columns_and_indexes(engine)
    assert "session_id" in columns
    assert "ix_platform_audit_logs_session_id" in indexes

    # The mapped column is now usable, e.g. login writes an audit row.
    factory = create_session_factory(engine)
    async with factory() as session:
        session.add(
            AuditLog(
                id="a" * 32,
                user_id="u" * 32,
                username_snapshot="alice",
                action="login",
            )
        )
        await session.commit()

    # A second startup must be a no-op, not an error.
    await init_platform_schema(engine, settings)
    columns, indexes = await _audit_columns_and_indexes(engine)
    assert "session_id" in columns
    assert "ix_platform_audit_logs_session_id" in indexes

    await engine.dispose()


async def test_init_platform_schema_is_noop_on_fresh_database(tmp_path):
    url = f"sqlite+aiosqlite:///{tmp_path}/fresh.db"
    engine = create_platform_engine(Settings(database_url=url))
    settings = Settings(database_url=url)

    await init_platform_schema(engine, settings)
    await init_platform_schema(engine, settings)

    columns, indexes = await _audit_columns_and_indexes(engine)
    assert "session_id" in columns
    assert "ix_platform_audit_logs_session_id" in indexes

    await engine.dispose()
