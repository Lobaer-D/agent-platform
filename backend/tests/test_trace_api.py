from datetime import datetime

from sqlalchemy import select

from agentscope.app.storage import SessionConfig
from agentscope.message import Msg, TextBlock

from agent_platform.db.models import (
    AgentAssignment,
    AuditLog,
    User,
)
from agent_platform.security.auth import hash_password
from tests.test_admin_users import _admin_id, _seed_agent
from tests.test_auth_api import auth, login


async def _setup(client, app, username="traceuser"):
    admin_token = await login(client)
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
    return admin_token, user_id, agent_id


async def _seed_session(app, user_id, agent_id, session_id=None):
    session_id = session_id or "s" * 32
    await app.state.storage.upsert_session(
        user_id,
        agent_id,
        SessionConfig(workspace_id="w1", name="测试会话"),
        session_id=session_id,
    )
    await app.state.storage.upsert_message(
        user_id,
        session_id,
        Msg(
            name="user",
            role="user",
            content=[TextBlock(text="你好")],
            id="m1",
        ),
    )
    return session_id


async def test_admin_lists_and_reads_live_session(client, app):
    token, user_id, agent_id = await _setup(client, app)
    session_id = await _seed_session(app, user_id, agent_id)

    listing = await client.get(
        "/api/admin/traces/sessions",
        headers=auth(token),
        params={"user_id": user_id},
    )
    assert listing.status_code == 200, listing.text
    body = listing.json()
    assert body["total"] == 1
    assert body["items"][0]["session_id"] == session_id
    assert body["items"][0]["source"] == "live"

    messages = await client.get(
        f"/api/admin/traces/sessions/{session_id}/messages",
        headers=auth(token),
        params={"user_id": user_id, "agent_id": agent_id},
    )
    assert messages.status_code == 200, messages.text
    assert messages.json()["source"] == "live"
    assert messages.json()["messages"][0]["content"][0]["text"] == "你好"

    summary = await client.get(
        f"/api/admin/traces/sessions/{session_id}/summary",
        headers=auth(token),
        params={"user_id": user_id, "agent_id": agent_id},
    )
    assert summary.status_code == 200, summary.text
    assert summary.json()["message_count"] == 1


async def test_admin_reads_archived_session_after_delete(client, app):
    token, user_id, agent_id = await _setup(client, app, "traceuser2")
    session_id = await _seed_session(app, user_id, agent_id)

    assert await app.state.storage.delete_session(
        user_id, agent_id, session_id
    )

    listing = await client.get(
        "/api/admin/traces/sessions",
        headers=auth(token),
        params={"user_id": user_id, "scope": "archived"},
    )
    assert listing.status_code == 200, listing.text
    assert listing.json()["items"][0]["source"] == "archived"

    messages = await client.get(
        f"/api/admin/traces/sessions/{session_id}/messages",
        headers=auth(token),
        params={"user_id": user_id, "agent_id": agent_id},
    )
    assert messages.status_code == 200, messages.text
    assert messages.json()["source"] == "archived"
    assert messages.json()["messages"][0]["content"][0]["text"] == "你好"


async def test_messages_view_is_audited(client, app):
    token, user_id, agent_id = await _setup(client, app, "traceuser3")
    session_id = await _seed_session(app, user_id, agent_id)

    response = await client.get(
        f"/api/admin/traces/sessions/{session_id}/messages",
        headers=auth(token),
        params={"user_id": user_id, "agent_id": agent_id},
    )
    assert response.status_code == 200, response.text

    async with app.state.platform_session_factory() as session:
        logs = (
            await session.execute(
                select(AuditLog).where(AuditLog.action == "trace.view")
            )
        ).scalars().all()
    assert len(logs) == 1
    assert logs[0].resource_id == session_id
    assert logs[0].detail["target_user_id"] == user_id


async def test_non_admin_cannot_read_traces(client, app):
    _, user_id, _ = await _setup(client, app, "traceuser4")
    user_token = await login(client, "traceuser4", "trace123")

    response = await client.get(
        "/api/admin/traces/sessions",
        headers=auth(user_token),
        params={"user_id": user_id},
    )
    assert response.status_code == 403


async def test_langfuse_link_disabled_by_default(client, app):
    token = await login(client)
    resp = await client.get(
        "/api/admin/traces/langfuse-link",
        headers=auth(token),
        params={"session_id": "s" * 32},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"enabled": False, "url": None}


async def test_langfuse_link_reports_url_when_enabled(
    client, app, monkeypatch
):
    token = await login(client)
    url = "https://langfuse.example/project/p/traces?sessionId=s"
    app.state.langfuse_runtime = object()
    monkeypatch.setattr(
        "agent_platform.trace.api.build_trace_url",
        lambda settings, session_id: url,
    )

    resp = await client.get(
        "/api/admin/traces/langfuse-link",
        headers=auth(token),
        params={"session_id": "s" * 32},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"enabled": True, "url": url}

    anonymous = await client.get(
        "/api/admin/traces/langfuse-link",
        params={"session_id": "s" * 32},
    )
    assert anonymous.status_code == 401


async def test_langfuse_link_ignores_url_without_runtime(
    client, app, monkeypatch
):
    token = await login(client)
    monkeypatch.setattr(
        "agent_platform.trace.api.build_trace_url",
        lambda settings, session_id: "https://langfuse.example/trace",
    )
    app.state.langfuse_runtime = None

    resp = await client.get(
        "/api/admin/traces/langfuse-link",
        headers=auth(token),
        params={"session_id": "s" * 32},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"enabled": False, "url": None}


async def test_other_users_session_is_not_readable(client, app):
    token, user_id, agent_id = await _setup(client, app, "traceuser5")
    other_user_id = "o" * 32
    async with app.state.platform_session_factory() as session:
        session.add(
            User(
                id=other_user_id,
                username="traceother",
                password_hash=hash_password("trace123"),
                role="user",
            )
        )
        await session.commit()
    session_id = await _seed_session(
        app, user_id, agent_id, session_id="q" * 32
    )

    response = await client.get(
        f"/api/admin/traces/sessions/{session_id}/messages",
        headers=auth(token),
        params={"user_id": other_user_id, "agent_id": agent_id},
    )
    assert response.status_code == 404
