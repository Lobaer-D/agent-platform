from datetime import datetime

from sqlalchemy import select

from agentscope.app.storage import SessionConfig
from agentscope.message import Msg, TextBlock

from agent_platform.db.models import (
    AgentAssignment,
    User,
)
from agent_platform.security.auth import hash_password
from agent_platform.trace.archive import ArchiveStore
from agent_platform.trace.service import TraceService
from tests.test_admin_users import _admin_id, _seed_agent


async def _seed(app, username="traceuser"):
    admin_id = await _admin_id(app)
    agent_id = await _seed_agent(app, admin_id, "Trace Agent")
    user_id = "u" * 32
    async with app.state.platform_session_factory() as session:
        user = await session.get(User, user_id)
        if user is None:
            session.add(
                User(
                    id=user_id,
                    username=username,
                    password_hash=hash_password("trace123"),
                    display_name="Trace User",
                    role="user",
                )
            )
        session.add(
            AgentAssignment(
                id="a" * 32,
                user_id=user_id,
                owner_id=admin_id,
                agent_id=agent_id,
            )
        )
        await session.commit()
    return user_id, agent_id


def _service(app):
    return TraceService(
        storage=app.state.storage,
        archive_store=ArchiveStore(app.state.platform_session_factory),
        session_factory=app.state.platform_session_factory,
        settings=app.state.settings,
    )


async def test_service_merges_live_and_archived(app):
    user_id, agent_id = await _seed(app)
    live_id = "l" * 32
    archived_id = "r" * 32

    await app.state.storage.upsert_session(
        user_id,
        agent_id,
        SessionConfig(workspace_id="w-live", name="在线会话"),
        session_id=live_id,
    )
    await app.state.storage.upsert_message(
        user_id,
        live_id,
        Msg(
            name="user",
            role="user",
            content=[TextBlock(text="你好")],
            id="m1",
        ),
    )

    archive = ArchiveStore(app.state.platform_session_factory)
    await archive.archive_session(
        session_id=archived_id,
        user_id=user_id,
        agent_id=agent_id,
        agent_name="Trace Agent",
        workspace_id="w-archived",
        name="已删除会话",
        created_at=datetime(2026, 12, 1, 9, 0, 0),
        updated_at=datetime(2026, 12, 1, 10, 0, 0),
        deleted_at=datetime(2026, 12, 2, 10, 0, 0),
        retention_days=90,
        messages=[
            {
                "id": "m1",
                "role": "user",
                "name": "user",
                "content": [{"type": "text", "text": "旧消息"}],
                "created_at": "2026-12-01T09:00:00",
            }
        ],
    )

    service = _service(app)
    listing = await service.list_sessions(user_id=user_id)

    assert listing["total"] == 2
    assert {item["source"] for item in listing["items"]} == {
        "live",
        "archived",
    }

    live_messages = await service.list_messages(
        user_id=user_id,
        session_id=live_id,
        agent_id=agent_id,
    )
    assert live_messages["source"] == "live"
    assert live_messages["messages"][0]["content"][0]["text"] == "你好"

    archived_messages = await service.list_messages(
        user_id=user_id,
        session_id=archived_id,
        agent_id=agent_id,
    )
    assert archived_messages["source"] == "archived"
    assert archived_messages["messages"][0]["content"][0]["text"] == "旧消息"

    live_summary = await service.summary(
        user_id=user_id,
        session_id=live_id,
        agent_id=agent_id,
    )
    assert live_summary["source"] == "live"
    assert live_summary["message_count"] == 1

    archived_summary = await service.summary(
        user_id=user_id,
        session_id=archived_id,
        agent_id=agent_id,
    )
    assert archived_summary["source"] == "archived"
    assert archived_summary["message_count"] == 1


async def test_service_rejects_unknown_session(app):
    user_id, agent_id = await _seed(app, username="traceuser2")
    service = _service(app)

    try:
        await service.list_messages(
            user_id=user_id,
            session_id="x" * 32,
            agent_id=agent_id,
        )
    except KeyError:
        pass
    else:
        raise AssertionError("expected KeyError")
