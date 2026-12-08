from datetime import timedelta

from agent_platform.db.models import AuditLog, utcnow
from tests.test_auth_api import auth
from tests.test_trace_api import _seed_session, _setup


async def test_operations_exact_and_window(client, app):
    token, user_id, agent_id = await _setup(client, app)
    session_id = await _seed_session(app, user_id, agent_id)
    now = utcnow()
    async with app.state.platform_session_factory() as session:
        session.add_all([
            AuditLog(
                id="e" * 32,
                user_id=user_id,
                username_snapshot="traceuser",
                action="chat.submit",
                resource_type="session",
                session_id=session_id,
                created_at=now,
            ),
            AuditLog(
                id="f" * 32,
                user_id=user_id,
                username_snapshot="traceuser",
                action="login",
                resource_type="user",
                created_at=now - timedelta(days=30),
            ),
        ])
        await session.commit()

    resp = await client.get(
        f"/api/admin/traces/sessions/{session_id}/operations",
        headers=auth(token),
        params={"user_id": user_id},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    actions = {item["action"]: item["correlation"] for item in body["items"]}
    assert actions["chat.submit"] == "session"
    assert "login" not in actions
    assert body["truncated"] is False


async def test_operations_time_window_is_bounded(client, app):
    token, user_id, agent_id = await _setup(client, app)
    session_id = await _seed_session(app, user_id, agent_id)
    old = utcnow() - timedelta(days=2)
    async with app.state.platform_session_factory() as session:
        session.add(
            AuditLog(
                id="g" * 32,
                user_id=user_id,
                username_snapshot="traceuser",
                action="space.delete",
                resource_type="space",
                detail={"agent_id": agent_id},
                created_at=old,
            )
        )
        await session.commit()

    resp = await client.get(
        f"/api/admin/traces/sessions/{session_id}/operations",
        headers=auth(token),
        params={"user_id": user_id},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["items"] == []
