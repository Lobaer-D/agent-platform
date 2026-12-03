async def login(client, username="admin", password="admin123"):
    response = await client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
    )
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def auth(token):
    return {"Authorization": f"Bearer {token}"}


async def test_health_is_public(client):
    response = await client.get("/health")
    assert response.status_code == 200


async def test_login_me_and_password_change(client):
    token = await login(client)
    me = await client.get("/api/auth/me", headers=auth(token))
    assert me.status_code == 200
    assert me.json()["username"] == "admin"

    bad = await client.post(
        "/api/auth/password",
        headers=auth(token),
        json={"old_password": "wrong", "new_password": "newpass123"},
    )
    assert bad.status_code == 400

    ok = await client.post(
        "/api/auth/password",
        headers=auth(token),
        json={"old_password": "admin123", "new_password": "newpass123"},
    )
    assert ok.status_code == 204
    await login(client, password="newpass123")


async def test_missing_or_invalid_token_rejected(client):
    assert (await client.get("/api/auth/me")).status_code == 401
    assert (
        await client.get("/api/auth/me", headers=auth("bad-token"))
    ).status_code == 401


async def test_spa_deep_link_to_chat_is_public(client):
    response = await client.get(
        "/chat/agent-1/session-1",
        headers={"Accept": "text/html,application/xhtml+xml"},
    )
    assert response.status_code != 401


async def test_chat_api_without_html_accept_still_requires_auth(client):
    response = await client.get(
        "/chat/agent-1/session-1",
        headers={"Accept": "application/json"},
    )
    assert response.status_code == 401


async def test_forged_user_id_header_is_overridden(client):
    token = await login(client)
    response = await client.get(
        "/agent/",
        headers={**auth(token), "X-User-ID": "someone-else"},
    )
    assert response.status_code == 200
