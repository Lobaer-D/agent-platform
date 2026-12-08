import pytest
from sqlalchemy import select

from agentscope.app.storage import SessionConfig
from agentscope.message import Msg, TextBlock, ToolCallBlock

from agent_platform.app.config import Settings
from agent_platform.db.engine import (
    create_platform_engine,
    create_session_factory,
)
from agent_platform.db.models import PlatformBase, TraceMessage, TraceSession
from agent_platform.trace.archive import ArchiveStore
from agent_platform.trace.storage import ArchivingStorage, delete_actor

USER_ID = "u" * 32
AGENT_ID = "agent-1"


def _config(name="会话"):
    return SessionConfig(workspace_id="w1", name=name)


async def _make_storage(tmp_path, archive_store=None, retention_days=90):
    url = f"sqlite+aiosqlite:///{tmp_path}/p.db"
    engine = create_platform_engine(Settings(database_url=url))
    async with engine.begin() as conn:
        await conn.run_sync(PlatformBase.metadata.create_all)
    factory = create_session_factory(engine)
    store = archive_store or ArchiveStore(factory)
    storage = ArchivingStorage(
        url,
        archive_store=store,
        retention_days=retention_days,
    )
    return engine, factory, storage


async def test_delete_session_archives_all_messages(tmp_path):
    engine, factory, storage = await _make_storage(tmp_path)
    async with storage:
        await storage.upsert_session(
            USER_ID, AGENT_ID, _config(), session_id="s" * 32
        )
        await storage.upsert_message(
            USER_ID,
            "s" * 32,
            Msg(
                name="user",
                role="user",
                content=[TextBlock(text="hello")],
                id="m1",
            ),
        )
        await storage.upsert_message(
            USER_ID,
            "s" * 32,
            Msg(
                name="assistant",
                role="assistant",
                content=[
                    ToolCallBlock(id="c1", name="Bash", input="{}"),
                ],
                id="m2",
            ),
        )

        with delete_actor(USER_ID, "alice"):
            assert await storage.delete_session(
                USER_ID, AGENT_ID, "s" * 32
            )

        assert await storage.get_session(USER_ID, AGENT_ID, "s" * 32) is None

    async with factory() as session:
        row = await session.get(TraceSession, "s" * 32)
        assert row is not None
        assert row.deleted_by == USER_ID
        assert row.deleted_by_username == "alice"
        assert row.message_count == 2
        messages = (
            await session.execute(
                select(TraceMessage).where(
                    TraceMessage.session_id == "s" * 32
                )
            )
        ).scalars().all()
        assert {message.msg_id for message in messages} == {"m1", "m2"}

    await engine.dispose()


async def test_delete_message_does_not_archive_live_compaction(tmp_path):
    engine, factory, storage = await _make_storage(tmp_path)
    async with storage:
        await storage.upsert_session(
            USER_ID, AGENT_ID, _config(), session_id="s" * 32
        )
        await storage.upsert_message(
            USER_ID,
            "s" * 32,
            Msg(
                name="user",
                role="user",
                content=[TextBlock(text="hello")],
                id="m1",
            ),
        )

        # AgentScope calls this when completed Live segments leave its
        # bounded runtime window; it is not a user delete.
        assert await storage.delete_message(USER_ID, "s" * 32, "m1")
        assert await storage.get_message(USER_ID, "s" * 32, "m1") is None

    async with factory() as session:
        row = await session.get(TraceMessage, ("s" * 32, "m1"))
        assert row is None

    await engine.dispose()


async def test_oversized_session_aborts_archive(tmp_path, monkeypatch):
    engine, factory, storage = await _make_storage(tmp_path)
    page = [
        Msg(
            name="user",
            role="user",
            content=[TextBlock(text="x")],
            id="m1",
        )
    ]
    calls = 0

    async def always_more(user_id, session_id, limit=50, before=None):
        nonlocal calls
        calls += 1
        return page, True

    monkeypatch.setattr(storage, "list_messages", always_more)

    with pytest.raises(RuntimeError, match="too large to archive"):
        await storage._all_messages(USER_ID, "s" * 32)
    assert calls == 100

    async with storage:
        await storage.upsert_session(
            USER_ID, AGENT_ID, _config(), session_id="s" * 32
        )
        with pytest.raises(RuntimeError, match="too large to archive"):
            await storage.delete_session(USER_ID, AGENT_ID, "s" * 32)
        assert (
            await storage.get_session(USER_ID, AGENT_ID, "s" * 32)
            is not None
        )

    await engine.dispose()


class _FailingStore:
    async def archive_session(self, **kwargs):
        raise RuntimeError("archive unavailable")


async def test_archive_failure_blocks_delete(tmp_path):
    engine, factory, _ = await _make_storage(tmp_path)
    storage = ArchivingStorage(
        f"sqlite+aiosqlite:///{tmp_path}/p.db",
        archive_store=_FailingStore(),
        retention_days=90,
    )
    async with storage:
        await storage.upsert_session(
            USER_ID, AGENT_ID, _config(), session_id="s" * 32
        )
        with pytest.raises(RuntimeError):
            await storage.delete_session(USER_ID, AGENT_ID, "s" * 32)

        assert (
            await storage.get_session(USER_ID, AGENT_ID, "s" * 32)
            is not None
        )

    await engine.dispose()
