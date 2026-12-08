from datetime import datetime, timedelta

from agent_platform.app.config import Settings
from agent_platform.db.engine import create_platform_engine, create_session_factory
from agent_platform.db.models import PlatformBase, SandboxAssignment, utcnow
from agent_platform.workspace.sandbox.assignments import SandboxAssignmentStore

WORKSPACE_ID = "a" * 32
USER_ID = "b" * 32


async def _make_store(tmp_path):
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path}/p.db")
    engine = create_platform_engine(settings)
    async with engine.begin() as conn:
        await conn.run_sync(PlatformBase.metadata.create_all)
    return engine, SandboxAssignmentStore(create_session_factory(engine))


async def test_ensure_creates_cold_row(tmp_path):
    engine, store = await _make_store(tmp_path)

    await store.ensure(
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        agent_id="agent-1",
        session_id="session-1",
        image="python:3.11-slim",
    )

    row = await store.get(WORKSPACE_ID)
    assert row is not None
    assert row.user_id == USER_ID
    assert row.agent_id == "agent-1"
    assert row.session_id == "session-1"
    assert row.image == "python:3.11-slim"
    assert row.state == "cold"
    assert row.sandbox_id is None
    await engine.dispose()


async def test_ensure_keeps_state_and_refreshes_identity(tmp_path):
    engine, store = await _make_store(tmp_path)
    await store.ensure(
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        agent_id="agent-1",
        session_id="session-1",
    )
    await store.set_state(
        WORKSPACE_ID,
        "running",
        sandbox_id="sandbox-1",
        expires_at=utcnow() + timedelta(hours=1),
    )

    await store.ensure(
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        agent_id="agent-2",
        session_id="session-2",
    )

    row = await store.get(WORKSPACE_ID)
    assert row.state == "running"
    assert row.sandbox_id == "sandbox-1"
    assert row.agent_id == "agent-2"
    assert row.session_id == "session-2"
    await engine.dispose()


async def test_ensure_updates_image_digest(tmp_path):
    engine, store = await _make_store(tmp_path)
    await store.ensure(
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        agent_id="agent-1",
        session_id=None,
        image="image:1",
        image_digest="digest-1",
    )

    await store.ensure(
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        agent_id="agent-1",
        session_id=None,
        image="image:2",
        image_digest="digest-2",
    )

    row = await store.get(WORKSPACE_ID)
    assert row.image == "image:2"
    assert row.image_digest == "digest-2"

    # Empty values do not erase what was recorded.
    await store.ensure(
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        agent_id="agent-1",
        session_id=None,
    )
    row = await store.get(WORKSPACE_ID)
    assert row.image == "image:2"
    assert row.image_digest == "digest-2"
    await engine.dispose()


async def test_set_state_updates_runtime_fields(tmp_path):
    engine, store = await _make_store(tmp_path)
    await store.ensure(
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        agent_id="agent-1",
        session_id=None,
    )
    expires_at = datetime(2026, 1, 1, 12, 0, 0)

    await store.set_state(
        WORKSPACE_ID,
        "running",
        sandbox_id="sandbox-1",
        expires_at=expires_at,
    )

    row = await store.get(WORKSPACE_ID)
    assert row.state == "running"
    assert row.sandbox_id == "sandbox-1"
    assert row.expires_at == expires_at
    await engine.dispose()


async def test_set_state_ignores_missing_row(tmp_path):
    engine, store = await _make_store(tmp_path)

    await store.set_state("missing", "running")

    assert await store.get("missing") is None
    await engine.dispose()


async def test_touch_refreshes_last_active(tmp_path):
    engine, store = await _make_store(tmp_path)
    await store.ensure(
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        agent_id="agent-1",
        session_id=None,
    )
    async with store._session_factory() as db:
        row = await db.get(SandboxAssignment, WORKSPACE_ID)
        row.last_active_at = datetime(2020, 1, 1)
        await db.commit()

    await store.touch(WORKSPACE_ID)

    row = await store.get(WORKSPACE_ID)
    assert row.last_active_at > datetime(2020, 1, 1)
    await engine.dispose()


async def test_delete_removes_row(tmp_path):
    engine, store = await _make_store(tmp_path)
    await store.ensure(
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        agent_id="agent-1",
        session_id=None,
    )

    await store.delete(WORKSPACE_ID)

    assert await store.get(WORKSPACE_ID) is None
    await engine.dispose()


async def test_count_active_counts_creating_and_running(tmp_path):
    engine, store = await _make_store(tmp_path)
    for index, (user_id, state) in enumerate(
        (
            (USER_ID, "running"),
            (USER_ID, "creating"),
            (USER_ID, "cold"),
            ("c" * 32, "running"),
            ("c" * 32, "paused"),
        )
    ):
        await store.ensure(
            workspace_id=f"{index}" * 32,
            user_id=user_id,
            agent_id="agent-1",
            session_id=None,
        )
        await store.set_state(f"{index}" * 32, state)

    assert await store.count_active() == 3
    assert await store.count_active(user_id=USER_ID) == 2
    await engine.dispose()


async def test_list_by_state_filters(tmp_path):
    engine, store = await _make_store(tmp_path)
    for index, state in enumerate(("cold", "running", "cold")):
        workspace_id = f"{index}" * 32
        await store.ensure(
            workspace_id=workspace_id,
            user_id=USER_ID,
            agent_id="agent-1",
            session_id=None,
            state=state,
        )

    rows = await store.list_by_state("cold")

    assert {row.workspace_id for row in rows} == {"0" * 32, "2" * 32}
    await engine.dispose()
