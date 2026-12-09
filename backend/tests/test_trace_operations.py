from datetime import timedelta

from agent_platform.db.models import AuditLog, TraceSession, User, utcnow
from agent_platform.security.auth import hash_password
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


async def test_operations_time_window_correlates_target_user(client, app):
    token, user_id, agent_id = await _setup(client, app)
    session_id = await _seed_session(app, user_id, agent_id)
    record = await app.state.storage.get_session(
        user_id, agent_id, session_id
    )
    assert record is not None
    base = record.created_at
    other_user_id = "v" * 32
    async with app.state.platform_session_factory() as session:
        session.add(
            User(
                id=other_user_id,
                username="traceotherwin",
                password_hash=hash_password("trace123"),
                display_name="Other Window User",
                role="user",
            )
        )
        session.add_all([
            AuditLog(
                id="h" * 32,
                user_id=other_user_id,
                username_snapshot="traceotherwin",
                action="other.window",
                resource_type="space",
                created_at=base + timedelta(minutes=1),
            ),
            AuditLog(
                id="i" * 32,
                user_id=user_id,
                username_snapshot="traceuser",
                action="target.window",
                resource_type="space",
                created_at=base + timedelta(minutes=2),
            ),
        ])
        await session.commit()

    resp = await client.get(
        f"/api/admin/traces/sessions/{session_id}/operations",
        headers=auth(token),
        params={"user_id": user_id},
    )
    assert resp.status_code == 200, resp.text
    actions = {
        item["action"]: item["correlation"]
        for item in resp.json()["items"]
    }
    assert actions["target.window"] == "time_window"
    assert "other.window" not in actions


async def test_operations_time_window_upper_bound_is_inclusive(client, app):
    token, user_id, agent_id = await _setup(client, app)
    session_id = await _seed_session(app, user_id, agent_id)
    record = await app.state.storage.get_session(
        user_id, agent_id, session_id
    )
    assert record is not None
    ended_at = record.updated_at or record.created_at
    edge = ended_at + timedelta(minutes=5)
    async with app.state.platform_session_factory() as session:
        session.add_all([
            AuditLog(
                id="j" * 32,
                user_id=user_id,
                username_snapshot="traceuser",
                action="boundary.included",
                resource_type="space",
                created_at=edge,
            ),
            AuditLog(
                id="k" * 32,
                user_id=user_id,
                username_snapshot="traceuser",
                action="boundary.excluded",
                resource_type="space",
                created_at=edge + timedelta(seconds=1),
            ),
        ])
        await session.commit()

    resp = await client.get(
        f"/api/admin/traces/sessions/{session_id}/operations",
        headers=auth(token),
        params={"user_id": user_id},
    )
    assert resp.status_code == 200, resp.text
    actions = {item["action"] for item in resp.json()["items"]}
    assert "boundary.included" in actions
    assert "boundary.excluded" not in actions


async def test_archived_operations_window_ends_at_last_activity(client, app):
    token, user_id, agent_id = await _setup(client, app)
    session_id = await _seed_session(app, user_id, agent_id)
    assert await app.state.storage.delete_session(
        user_id, agent_id, session_id
    )

    # deleted_at is months after the last activity; the correlation window
    # must still end at updated_at + 5 minutes.
    last_activity = utcnow() - timedelta(days=60)
    async with app.state.platform_session_factory() as session:
        row = await session.get(TraceSession, session_id)
        assert row is not None
        row.created_at = last_activity - timedelta(minutes=10)
        row.updated_at = last_activity
        row.deleted_at = last_activity + timedelta(days=90)
        session.add_all([
            AuditLog(
                id="l" * 32,
                user_id=user_id,
                username_snapshot="traceuser",
                action="archived.inside",
                resource_type="space",
                created_at=last_activity + timedelta(minutes=2),
            ),
            AuditLog(
                id="m" * 32,
                user_id=user_id,
                username_snapshot="traceuser",
                action="archived.outside",
                resource_type="space",
                created_at=last_activity + timedelta(days=1),
            ),
        ])
        await session.commit()

    resp = await client.get(
        f"/api/admin/traces/sessions/{session_id}/operations",
        headers=auth(token),
        params={"user_id": user_id},
    )
    assert resp.status_code == 200, resp.text
    actions = {item["action"] for item in resp.json()["items"]}
    assert "archived.inside" in actions
    assert "archived.outside" not in actions


async def test_operations_reports_true_total_beyond_fetch_limit(client, app):
    token, user_id, agent_id = await _setup(client, app)
    session_id = await _seed_session(app, user_id, agent_id)
    base = utcnow() - timedelta(days=1)
    async with app.state.platform_session_factory() as session:
        session.add_all(
            AuditLog(
                id=f"{index:032d}",
                user_id=user_id,
                username_snapshot="traceuser",
                action="bulk.op",
                resource_type="session",
                session_id=session_id,
                created_at=base + timedelta(seconds=index),
            )
            for index in range(510)
        )
        await session.commit()

    resp = await client.get(
        f"/api/admin/traces/sessions/{session_id}/operations",
        headers=auth(token),
        params={"user_id": user_id},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == 510
    assert body["truncated"] is True
    assert len(body["items"]) == 500
