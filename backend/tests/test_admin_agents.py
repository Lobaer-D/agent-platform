from tests.test_admin_users import _admin_id, _seed_agent
from tests.test_auth_api import auth, login


async def _seed_credential(app, owner_id: str) -> str:
    from agentscope.credential import CredentialFactory

    credential = CredentialFactory.from_dict(
        {
            "id": "cred-1",
            "type": "openai_credential",
            "name": "test-key",
            "api_key": "sk-test",
        }
    )
    return await app.state.storage.upsert_credential(owner_id, credential)


async def test_bind_model_and_user_can_see_it(client, app):
    token = await login(client)
    admin_id = await _admin_id(app)
    agent_id = await _seed_agent(app, admin_id, "Writer")
    credential_id = await _seed_credential(app, admin_id)

    bound = await client.put(
        f"/api/admin/agents/{agent_id}/model?owner_id={admin_id}",
        headers=auth(token),
        json={
            "type": "openai_credential",
            "credential_id": credential_id,
            "model": "gpt-4o-mini",
            "model_class": "",
            "parameters": {},
        },
    )
    assert bound.status_code == 200, bound.text

    created = await client.post(
        "/api/admin/users",
        headers=auth(token),
        json={"username": "carol", "password": "carol123"},
    )
    user_id = created.json()["id"]
    await client.put(
        f"/api/admin/users/{user_id}/agents",
        headers=auth(token),
        json={"agents": [{"owner_id": admin_id, "agent_id": agent_id}]},
    )

    user_token = await login(client, "carol", "carol123")
    mine = await client.get("/api/agents", headers=auth(user_token))
    assert mine.status_code == 200, mine.text
    assert mine.json()["items"][0]["agent_id"] == agent_id
    assert (
        mine.json()["items"][0]["default_chat_model_config"]["credential_id"]
        == credential_id
    )

    creds = await client.get("/credential/", headers=auth(user_token))
    assert creds.status_code == 200
    assert any(c["id"] == credential_id for c in creds.json()["credentials"])

    listed = await client.get("/api/admin/agents", headers=auth(token))
    assert any(a["agent_id"] == agent_id for a in listed.json()["items"])
