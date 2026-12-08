from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from agent_platform.app.config import Settings
from agent_platform.db.engine import (
    create_platform_engine,
    create_session_factory,
)
from agent_platform.db.models import PlatformBase, TraceMessage, TraceSession
from agent_platform.trace.archive import ArchiveStore


@pytest.fixture
async def archive_env(tmp_path):
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path}/p.db")
    engine = create_platform_engine(settings)
    async with engine.begin() as conn:
        await conn.run_sync(PlatformBase.metadata.create_all)
    yield ArchiveStore(create_session_factory(engine)), create_session_factory(
        engine
    )
    await engine.dispose()


def _messages():
    return [
        {
            "id": "m1",
            "role": "user",
            "name": "u",
            "created_at": "2026-12-08T10:00:00",
            "content": [{"type": "text", "text": "hi"}],
        },
        {
            "id": "m2",
            "role": "assistant",
            "name": "a",
            "created_at": "2026-12-08T10:00:01",
            "finished_at": "2026-12-08T10:00:02",
            "usage": {"input_tokens": 10, "output_tokens": 4},
            "content": [
                {
                    "type": "tool_call",
                    "id": "c1",
                    "name": "Bash",
                    "created_at": "2026-12-08T10:00:01",
                    "finished_at": "2026-12-08T10:00:01.500000",
                },
                {
                    "type": "tool_result",
                    "id": "c1",
                    "name": "Bash",
                    "state": "error",
                    "output": "boom",
                },
            ],
        },
    ]


async def test_archive_session_writes_stats_and_messages(archive_env):
    store, factory = archive_env
    deleted_at = datetime(2026, 12, 8, 11, 0, 0)

    await store.archive_session(
        session_id="s1",
        user_id="u1",
        agent_id="a1",
        agent_name="Demo",
        workspace_id="w1",
        name="会话 A",
        created_at=datetime(2026, 12, 8, 9, 0, 0),
        updated_at=datetime(2026, 12, 8, 10, 30, 0),
        deleted_at=deleted_at,
        deleted_by="u1",
        deleted_by_username="alice",
        retention_days=90,
        messages=_messages(),
    )

    async with factory() as session:
        row = await session.get(TraceSession, "s1")
        assert row is not None
        assert row.user_id == "u1"
        assert row.agent_name == "Demo"
        assert row.message_count == 2
        assert row.tool_call_count == 1
        assert row.tool_error_count == 1
        assert row.total_tokens == 14
        assert row.deleted_by == "u1"
        assert row.deleted_by_username == "alice"
        assert row.retention_until is not None
        assert row.retention_until > row.deleted_at

        messages = (
            await session.execute(
                select(TraceMessage).where(TraceMessage.session_id == "s1")
            )
        ).scalars().all()
        assert {message.msg_id for message in messages} == {"m1", "m2"}


async def test_archive_session_is_idempotent(archive_env):
    store, factory = archive_env
    for count in (2, 1):
        await store.archive_session(
            session_id="s1",
            user_id="u1",
            agent_id="a1",
            created_at=datetime(2026, 12, 8, 9, 0, 0),
            updated_at=datetime(2026, 12, 8, 10, 0, 0),
            retention_days=0,
            messages=_messages()[:count],
        )

    async with factory() as session:
        rows = (
            await session.execute(
                select(TraceMessage).where(TraceMessage.session_id == "s1")
            )
        ).scalars().all()
        assert len(rows) == 2
        session_row = await session.get(TraceSession, "s1")
        assert session_row.retention_until is None
        assert session_row.message_count == 2


async def test_archive_message_without_session_row(archive_env):
    store, factory = archive_env

    await store.archive_message(
        session_id="s1",
        payload={
            "id": "m9",
            "role": "user",
            "name": "u",
            "created_at": "2026-12-08T10:00:00",
            "content": [],
        },
    )

    async with factory() as session:
        row = await session.get(TraceMessage, ("s1", "m9"))
        assert row is not None
        assert row.role == "user"


async def test_list_messages_uses_before_cursor(archive_env):
    store, _ = archive_env
    await store.archive_session(
        session_id="s1",
        user_id="u1",
        agent_id="a1",
        created_at=datetime(2026, 12, 8, 9, 0, 0),
        updated_at=datetime(2026, 12, 8, 10, 0, 0),
        retention_days=0,
        messages=_messages(),
    )

    latest, has_more = await store.list_messages("s1", limit=1)
    assert has_more is True
    assert [message["id"] for message in latest] == ["m2"]

    older, has_more = await store.list_messages("s1", before="m2", limit=1)
    assert has_more is False
    assert [message["id"] for message in older] == ["m1"]


async def test_purge_expired_removes_only_due_rows(archive_env):
    store, factory = archive_env
    now = datetime(2026, 12, 8, 12, 0, 0)
    for session_id, retention_until in (
        ("expired", now - timedelta(days=1)),
        ("future", now + timedelta(days=1)),
    ):
        await store.archive_session(
            session_id=session_id,
            user_id="u1",
            agent_id="a1",
            created_at=datetime(2026, 12, 1),
            updated_at=datetime(2026, 12, 2),
            deleted_at=datetime(2026, 12, 3),
            retention_days=90,
            messages=[{"id": f"{session_id}-m", "role": "user"}],
        )

    async with factory() as session:
        expired = await session.get(TraceSession, "expired")
        expired.retention_until = now - timedelta(days=1)
        future = await session.get(TraceSession, "future")
        future.retention_until = now + timedelta(days=1)
        await session.commit()

    removed = await store.purge_expired(now=now, batch_size=10)

    assert removed == 1
    async with factory() as session:
        assert await session.get(TraceSession, "expired") is None
        assert await session.get(TraceSession, "future") is not None
        expired_messages = (
            await session.execute(
                select(TraceMessage).where(
                    TraceMessage.session_id == "expired"
                )
            )
        ).scalars().all()
        assert expired_messages == []
