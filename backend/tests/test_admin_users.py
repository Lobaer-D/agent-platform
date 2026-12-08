from sqlalchemy import select

from agent_platform.db.models import User
from tests.test_auth_api import auth, login


async def _seed_agent(app, owner_id: str, name: str = "Demo") -> str:
    from agentscope.app.storage import AgentData, AgentRecord

    record = AgentRecord(user_id=owner_id, data=AgentData(name=name))
    return await app.state.storage.upsert_agent(owner_id, record)


async def _admin_id(app) -> str:
    async with app.state.platform_session_factory() as session:
        return (
            await session.scalar(select(User).where(User.username == "admin"))
        ).id


async def test_admin_crud_users(client, app):
    token = await login(client)
    created = await client.post(
        "/api/admin/users",
        headers=auth(token),
        json={"username": "alice", "password": "alice123", "display_name": "Alice"},
    )
    assert created.status_code == 201, created.text
    user_id = created.json()["id"]

    listing = await client.get("/api/admin/users", headers=auth(token))
    assert listing.status_code == 200
    assert any(u["username"] == "alice" for u in listing.json()["items"])

    disabled = await client.patch(
        f"/api/admin/users/{user_id}",
        headers=auth(token),
        json={"status": "disabled"},
    )
    assert disabled.status_code == 200

    denied = await client.post(
        "/api/auth/login",
        json={"username": "alice", "password": "alice123"},
    )
    assert denied.status_code == 403

    reset = await client.post(
        f"/api/admin/users/{user_id}/reset-password",
        headers=auth(token),
        json={"new_password": "alice456"},
    )
    assert reset.status_code == 204


async def test_assignments_replace_and_filter(client, app):
    admin_token = await login(client)
    admin_id = await _admin_id(app)
    agent_id = await _seed_agent(app, admin_id)

    created = await client.post(
        "/api/admin/users",
        headers=auth(admin_token),
        json={"username": "bob", "password": "bob12345"},
    )
    user_id = created.json()["id"]

    put = await client.put(
        f"/api/admin/users/{user_id}/agents",
        headers=auth(admin_token),
        json={"agents": [{"owner_id": admin_id, "agent_id": agent_id}]},
    )
    assert put.status_code == 200, put.text

    got = await client.get(
        f"/api/admin/users/{user_id}/agents", headers=auth(admin_token)
    )
    assert [a["agent_id"] for a in got.json()["items"]] == [agent_id]

    user_token = await login(client, "bob", "bob12345")
    assert (
        await client.get("/api/admin/users", headers=auth(user_token))
    ).status_code == 403
    assert (
        await client.get("/agent/", headers=auth(user_token))
    ).status_code == 200


async def test_admin_cannot_disable_self(client):
    token = await login(client)
    me = await client.get("/api/auth/me", headers=auth(token))
    response = await client.patch(
        f"/api/admin/users/{me.json()['id']}",
        headers=auth(token),
        json={"status": "disabled"},
    )
    assert response.status_code == 400
