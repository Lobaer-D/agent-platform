from datetime import datetime, timedelta, timezone

from tests.test_admin_agents import _seed_credential
from tests.test_admin_users import _admin_id, _seed_agent
from tests.test_auth_api import auth, login


def _chat_model(credential_id: str) -> dict:
    return {
        "type": "openai_credential",
        "credential_id": credential_id,
        "model": "gpt-4o-mini",
        "model_class": "",
        "parameters": {},
    }


async def test_admin_preset_roundtrip(client, app):
    token = await login(client)
    admin_id = await _admin_id(app)
    agent_id = await _seed_agent(app, admin_id, "Writer")
    credential_id = await _seed_credential(app, admin_id)

    saved = await client.put(
        f"/api/admin/agents/{agent_id}/preset?owner_id={admin_id}",
        headers=auth(token),
        json={
            "chat_model_config": _chat_model(credential_id),
            "knowledge_config": {
                "knowledge_base_ids": [],
                "parameters": {},
            },
            "mcps": [],
            "skills": [],
        },
    )
    assert saved.status_code == 200, saved.text

    fetched = await client.get(
        f"/api/admin/agents/{agent_id}/preset?owner_id={admin_id}",
        headers=auth(token),
    )
    assert fetched.status_code == 200, fetched.text
    preset = fetched.json()["preset"]
    assert preset["chat_model_config"]["credential_id"] == credential_id

    listed = await client.get("/api/admin/agents", headers=auth(token))
    item = next(
        a for a in listed.json()["items"] if a["agent_id"] == agent_id
    )
    assert item["chat_model_config"]["credential_id"] == credential_id


async def test_preset_rejects_custom_voice_profile(client, app):
    token = await login(client)
    admin_id = await _admin_id(app)
    agent_id = await _seed_agent(app, admin_id, "Voice")
    credential_id = await _seed_credential(app, admin_id)

    rejected = await client.put(
        f"/api/admin/agents/{agent_id}/preset?owner_id={admin_id}",
        headers=auth(token),
        json={
            "tts_model_config": {
                "type": "openai_tts",
                "credential_id": credential_id,
                "model": "tts-1",
                "voice_profile_id": "vp-1",
                "parameters": {},
            }
        },
    )
    assert rejected.status_code == 400
    assert "语音档案" in rejected.json()["detail"]


async def test_platform_session_uses_admin_preset(client, app):
    token = await login(client)
    admin_id = await _admin_id(app)
    agent_id = await _seed_agent(app, admin_id, "Writer")
    credential_id = await _seed_credential(app, admin_id)

    saved = await client.put(
        f"/api/admin/agents/{agent_id}/preset?owner_id={admin_id}",
        headers=auth(token),
        json={
            "chat_model_config": _chat_model(credential_id),
            "permission_mode": "explore",
        },
    )
    assert saved.status_code == 200, saved.text

    created = await client.post(
        "/api/admin/users",
        headers=auth(token),
        json={"username": "dave", "password": "dave123"},
    )
    user_id = created.json()["id"]
    await client.put(
        f"/api/admin/users/{user_id}/agents",
        headers=auth(token),
        json={"agents": [{"owner_id": admin_id, "agent_id": agent_id}]},
    )

    user_token = await login(client, "dave", "dave123")
    session = await client.post(
        f"/api/agents/{agent_id}/sessions",
        headers=auth(user_token),
    )
    assert session.status_code == 201, session.text
    session_id = session.json()["session_id"]

    stored = await app.state.storage.get_session(
        user_id,
        agent_id,
        session_id,
    )
    assert stored is not None
    assert stored.state.permission_context.mode.value == "explore"
    # The placeholder title follows Beijing time, not the UTC server clock.
    named_at = datetime.strptime(stored.config.name, "%Y-%m-%d %H:%M:%S")
    beijing_now = datetime.now(timezone(timedelta(hours=8))).replace(tzinfo=None)
    assert abs((named_at - beijing_now).total_seconds()) < 120

    sessions = await client.get(
        "/sessions/",
        headers=auth(user_token),
        params={"agent_id": agent_id},
    )
    assert sessions.status_code == 200, sessions.text
    record = next(
        view["session"]
        for view in sessions.json()["sessions"]
        if view["session"]["id"] == session_id
    )
    assert (
        record["config"]["chat_model_config"]["credential_id"]
        == credential_id
    )

    # The admin's credential is readable but not writable by the user.
    visible = await client.get("/credential/", headers=auth(user_token))
    assert any(
        c["id"] == credential_id for c in visible.json()["credentials"]
    )
    denied = await client.post(
        "/credential/",
        headers=auth(user_token),
        json={"data": {"type": "openai_credential", "name": "x", "api_key": "y"}},
    )
    assert denied.status_code == 403

    renamed = await client.patch(
        f"/sessions/{session_id}",
        headers=auth(user_token),
        params={"agent_id": agent_id},
        json={"name": "my chat"},
    )
    assert renamed.status_code == 200, renamed.text

    reconfigured = await client.patch(
        f"/sessions/{session_id}",
        headers=auth(user_token),
        params={"agent_id": agent_id},
        json={"chat_model_config": _chat_model(credential_id)},
    )
    assert reconfigured.status_code == 403

    denied_workspace = await client.post(
        f"/workspace/mcp?agent_id={agent_id}&session_id={session_id}",
        headers=auth(user_token),
        json={
            "name": "x",
            "mcp_config": {"type": "http_mcp", "url": "http://localhost"},
        },
    )
    assert denied_workspace.status_code == 403
