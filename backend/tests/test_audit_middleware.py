import asyncio
import json

import pytest
from sqlalchemy import select

from agent_platform.api.middleware import AuditMiddleware
from agent_platform.db.models import AuditLog

from tests.test_auth_api import auth, login
from tests.test_spaces_api import _setup as _setup_platform
from tests.test_trace_api import _seed_session, _setup

USER_ID = "u" * 32
USERNAME = "traceuser"


class _CaptureApp:
    """Tiny ASGI app that records the body and returns a fixed status."""

    def __init__(self, status_code: int = 200) -> None:
        self.status_code = status_code
        self.received_body = b""

    async def __call__(self, scope, receive, send) -> None:
        while True:
            message = await receive()
            if message["type"] == "http.request":
                self.received_body += message.get("body", b"")
            if message["type"] != "http.request" or not message.get(
                "more_body", False
            ):
                break
        await send(
            {
                "type": "http.response.start",
                "status": self.status_code,
                "headers": [],
            }
        )
        await send({"type": "http.response.body", "body": b""})


async def _invoke(
    app,
    method: str,
    path: str,
    *,
    query: str = "",
    body: dict | None = None,
    status_code: int = 200,
) -> _CaptureApp:
    """Drive ``AuditMiddleware`` over a synthetic request.

    The downstream app is a 200-returning stub so intent extraction can
    be verified without a fully configured AgentScope agent/model.
    """
    downstream = _CaptureApp(status_code)
    middleware = AuditMiddleware(
        downstream, app.state.platform_session_factory
    )
    raw_body = b"" if body is None else json.dumps(body).encode("utf-8")
    messages = [
        {
            "type": "http.request",
            "body": raw_body,
            "more_body": False,
        }
    ]
    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "query_string": query.encode("latin-1"),
        "headers": [],
        "client": ("127.0.0.1", 12345),
        "state": {"user": {"id": USER_ID, "username": USERNAME}},
    }

    async def receive():
        if messages:
            return messages.pop(0)
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(_message):
        return None

    await middleware(scope, receive, send)
    return downstream


async def _wait_audit(app, action):
    for _ in range(50):
        async with app.state.platform_session_factory() as session:
            row = await session.scalar(
                select(AuditLog).where(AuditLog.action == action)
            )
        if row is not None:
            return row
        await asyncio.sleep(0.02)
    return None


async def _all_audits(app):
    async with app.state.platform_session_factory() as session:
        return (
            (await session.execute(select(AuditLog))).scalars().all()
        )


@pytest.mark.parametrize("path", ["/chat/", "/chat"])
async def test_chat_submit_records_session(app, path):
    body = {
        "agent_id": "a" * 32,
        "session_id": "s" * 32,
        "input": None,
    }
    downstream = await _invoke(app, "POST", path, body=body)
    assert downstream.received_body == json.dumps(body).encode("utf-8")

    row = await _wait_audit(app, "chat.submit")
    assert row is not None
    assert row.resource_type == "session"
    assert row.session_id == "s" * 32
    assert row.detail["agent_id"] == "a" * 32
    assert row.user_id == USER_ID


@pytest.mark.parametrize("path", ["/sessions/", "/sessions"])
async def test_session_create_records_detail_without_session_id(app, path):
    body = {"agent_id": "a" * 32, "workspace_id": "w1"}
    await _invoke(app, "POST", path, body=body)

    row = await _wait_audit(app, "session.create")
    assert row is not None
    assert row.resource_type == "session"
    assert row.session_id is None
    assert row.detail["agent_id"] == "a" * 32
    assert row.detail["workspace_id"] == "w1"


async def test_session_delete_records_path_and_query(app):
    await _invoke(
        app,
        "DELETE",
        "/sessions/" + "s" * 32,
        query="agent_id=" + "a" * 32,
    )

    row = await _wait_audit(app, "session.delete")
    assert row is not None
    assert row.resource_type == "session"
    assert row.session_id == "s" * 32
    assert row.detail["agent_id"] == "a" * 32


@pytest.mark.parametrize(
    "path",
    ["/sessions", "/sessions/", "/sessions/" + "s" * 32 + "/nested"],
)
async def test_session_delete_requires_single_id_segment(app, path):
    await _invoke(app, "DELETE", path, query="agent_id=" + "a" * 32)
    await asyncio.sleep(0.1)
    assert await _all_audits(app) == []


async def test_file_write_uses_query_path(app):
    await _invoke(
        app,
        "PUT",
        "/workspace/files/text",
        query=(
            "session_id=" + "s" * 32
            + "&agent_id=" + "a" * 32
            + "&path=notes%2Fhello.txt"
        ),
    )

    row = await _wait_audit(app, "file.write")
    assert row is not None
    assert row.resource_type == "workspace_file"
    assert row.resource_id == "notes/hello.txt"
    assert row.session_id == "s" * 32
    assert row.detail["agent_id"] == "a" * 32
    assert row.detail["path"] == "notes/hello.txt"


@pytest.mark.parametrize(
    ("method", "path", "action", "resource_id"),
    [
        (
            "POST",
            "/workspace/skill/upload",
            "skill.upload",
            None,
        ),
        (
            "POST",
            "/workspace/skill/from-library",
            "skill.upload",
            None,
        ),
        (
            "DELETE",
            "/workspace/skill/my-skill",
            "skill.delete",
            "my-skill",
        ),
        ("POST", "/workspace/mcp", "mcp.add", None),
        (
            "POST",
            "/workspace/mcp/from-library",
            "mcp.add",
            None,
        ),
        (
            "DELETE",
            "/workspace/mcp/my-mcp",
            "mcp.remove",
            "my-mcp",
        ),
    ],
)
async def test_workspace_operations_record_query_context(
    app, method, path, action, resource_id
):
    await _invoke(
        app,
        method,
        path,
        query="session_id=" + "s" * 32 + "&agent_id=" + "a" * 32,
    )

    row = await _wait_audit(app, action)
    assert row is not None
    assert row.session_id == "s" * 32
    assert row.detail["agent_id"] == "a" * 32
    assert row.resource_id == resource_id
    if resource_id is None:
        assert row.resource_type in ("skill", "mcp")
    else:
        assert row.resource_type == action.split(".")[0]


@pytest.mark.parametrize(
    ("table", "verb"),
    [
        ("agent", "create"),
        ("agent", "update"),
        ("agent", "delete"),
        ("credential", "create"),
        ("model", "create"),
    ],
)
async def test_admin_write_auditing_unchanged(app, table, verb):
    method = {"create": "POST", "update": "PUT", "delete": "DELETE"}[verb]
    await _invoke(app, method, f"/{table}/some-id")

    row = await _wait_audit(app, f"{table}.{verb}")
    assert row is not None
    assert row.resource_type == table


async def test_read_requests_are_not_audited(app):
    await _invoke(app, "GET", "/sessions/" + "s" * 32)
    await _invoke(
        app,
        "GET",
        "/workspace/files",
        query="session_id=" + "s" * 32 + "&agent_id=" + "a" * 32,
    )
    await asyncio.sleep(0.1)
    assert await _all_audits(app) == []


async def test_non_success_response_is_not_audited(app):
    await _invoke(
        app,
        "POST",
        "/chat/",
        body={"agent_id": "a" * 32, "session_id": "s" * 32},
        status_code=400,
    )
    await asyncio.sleep(0.1)
    assert await _all_audits(app) == []


async def test_session_delete_end_to_end(client, app):
    _, user_id, agent_id = await _setup(client, app, "traceaudit")
    session_id = await _seed_session(
        app, user_id, agent_id, session_id="e" * 32
    )
    token = await login(client, "traceaudit", "trace123")

    response = await client.delete(
        f"/sessions/{session_id}",
        params={"agent_id": agent_id},
        headers=auth(token),
    )
    assert response.status_code == 204, response.text

    row = await _wait_audit(app, "session.delete")
    assert row is not None
    assert row.session_id == session_id
    assert row.detail["agent_id"] == agent_id
    assert row.user_id == user_id


async def test_session_create_end_to_end(client, app):
    _, user_id, agent_id = await _setup(client, app, "traceaudit2")
    token = await login(client, "traceaudit2", "trace123")

    response = await client.post(
        "/sessions/",
        json={"agent_id": agent_id},
        headers=auth(token),
    )
    assert response.status_code == 201, response.text

    row = await _wait_audit(app, "session.create")
    assert row is not None
    assert row.session_id is None
    assert row.detail["agent_id"] == agent_id
    assert row.user_id == user_id


async def test_platform_session_create_is_audited(client, app):
    # The platform route needs a bound model and credential, so reuse the
    # spaces test setup rather than the bare trace fixture.
    _, token, user_id, agent_id = await _setup_platform(client, app)

    response = await client.post(
        f"/api/agents/{agent_id}/sessions",
        json={},
        headers=auth(token),
    )
    assert response.status_code == 201, response.text
    session_id = response.json()["session_id"]

    row = await _wait_audit(app, "session.create")
    assert row is not None
    assert row.resource_type == "session"
    assert row.resource_id == session_id
    assert row.session_id == session_id
    assert row.detail["agent_id"] == agent_id
    assert row.user_id == user_id
