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


async def test_admin_cannot_demote_self(client):
    token = await login(client)
    me = await client.get("/api/auth/me", headers=auth(token))
    response = await client.patch(
        f"/api/admin/users/{me.json()['id']}",
        headers=auth(token),
        json={"role": "user"},
    )
    assert response.status_code == 400
    assert "降级" in response.json()["detail"]


async def test_only_admin_cannot_disable_self(client):
    token = await login(client)
    me = await client.get("/api/auth/me", headers=auth(token))
    response = await client.patch(
        f"/api/admin/users/{me.json()['id']}",
        headers=auth(token),
        json={"status": "disabled"},
    )
    assert response.status_code == 400
    assert "不能禁用最后一个管理员" in response.json()["detail"]


async def test_delete_user_cleans_assignments_and_sessions(client, app):
    from agent_platform.db.models import AgentAssignment, User
    from tests.test_admin_agents import _seed_credential

    token = await login(client)
    admin_id = await _admin_id(app)
    agent_id = await _seed_agent(app, admin_id, "Writer")
    credential_id = await _seed_credential(app, admin_id)
    await client.put(
        f"/api/admin/agents/{agent_id}/preset?owner_id={admin_id}",
        headers=auth(token),
        json={
            "chat_model_config": {
                "type": "openai_credential",
                "credential_id": credential_id,
                "model": "gpt-4o-mini",
                "model_class": "",
                "parameters": {},
            }
        },
    )

    created = await client.post(
        "/api/admin/users",
        headers=auth(token),
        json={"username": "erase", "password": "erase123"},
    )
    user_id = created.json()["id"]
    await client.put(
        f"/api/admin/users/{user_id}/agents",
        headers=auth(token),
        json={"agents": [{"owner_id": admin_id, "agent_id": agent_id}]},
    )

    user_token = await login(client, "erase", "erase123")
    session = await client.post(
        f"/api/agents/{agent_id}/sessions", headers=auth(user_token)
    )
    assert session.status_code == 201, session.text
    assert await app.state.storage.list_sessions(user_id, agent_id) != []

    removed = await client.delete(
        f"/api/admin/users/{user_id}", headers=auth(token)
    )
    assert removed.status_code == 204, removed.text

    async with app.state.platform_session_factory() as session:
        assert await session.get(User, user_id) is None
        assert (
            await session.scalar(
                select(AgentAssignment).where(
                    AgentAssignment.user_id == user_id
                )
            )
        ) is None
    assert await app.state.storage.list_sessions(user_id, agent_id) == []


async def test_delete_user_guards(client, app):
    token = await login(client)
    me = await client.get("/api/auth/me", headers=auth(token))
    assert (
        await client.delete(
            f"/api/admin/users/{me.json()['id']}", headers=auth(token)
        )
    ).status_code == 400

    created = await client.post(
        "/api/admin/users",
        headers=auth(token),
        json={
            "username": "owner",
            "password": "owner123",
            "role": "admin",
        },
    )
    owner_id = created.json()["id"]
    await _seed_agent(app, owner_id, "Owned")
    response = await client.delete(
        f"/api/admin/users/{owner_id}", headers=auth(token)
    )
    assert response.status_code == 409
    assert "智能体" in response.json()["detail"]


async def test_delete_user_removes_space_directories(client, app):
    from agent_platform.db.models import PlatformSpace
    from agent_platform.spaces.service import space_dir

    token = await login(client)
    admin_id = await _admin_id(app)
    agent_id = await _seed_agent(app, admin_id, "Writer")
    created = await client.post(
        "/api/admin/users",
        headers=auth(token),
        json={"username": "spacey", "password": "spacey123"},
    )
    assert created.status_code == 201, created.text
    user_id = created.json()["id"]

    space_id = "a" * 32
    async with app.state.platform_session_factory() as session:
        session.add(
            PlatformSpace(
                id=space_id,
                user_id=user_id,
                agent_id=agent_id,
                name="空间",
            )
        )
        await session.commit()

    root = space_dir(app.state.settings, user_id, space_id)
    root.mkdir(parents=True, exist_ok=True)
    (root / "notes.txt").write_text("hello", encoding="utf-8")

    removed = await client.delete(
        f"/api/admin/users/{user_id}", headers=auth(token)
    )
    assert removed.status_code == 204, removed.text
    assert not root.exists()

    async with app.state.platform_session_factory() as session:
        assert await session.get(PlatformSpace, space_id) is None
