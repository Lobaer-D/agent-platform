from tests.test_admin_users import _admin_id
from tests.test_auth_api import auth, login


async def test_overview_counts_and_audit_filter(client, app):
    token = await login(client)  # writes a login audit row
    overview = await client.get("/api/admin/stats/overview", headers=auth(token))
    assert overview.status_code == 200
    body = overview.json()
    assert body["users_total"] >= 1
    assert body["today_logins"] >= 1
    assert isinstance(body["trend"], list) and len(body["trend"]) == 7

    logs = await client.get(
        "/api/admin/audit-logs?action=login", headers=auth(token)
    )
    assert logs.status_code == 200
    assert logs.json()["total"] >= 1
    assert all(item["action"] == "login" for item in logs.json()["items"])


async def test_sandbox_stats_reports_states_and_counters(client):
    token = await login(client)

    response = await client.get(
        "/api/admin/stats/sandboxes", headers=auth(token)
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert isinstance(body["states"], dict)
    assert body["active"] == (
        body["states"].get("creating", 0)
        + body["states"].get("running", 0)
    )
    assert "counters" in body["metrics"]
    assert "durations_ms" in body["metrics"]


async def test_user_cannot_read_stats(client):
    token = await login(client)
    created = await client.post(
        "/api/admin/users",
        headers=auth(token),
        json={"username": "dave", "password": "dave12345"},
    )
    user_token = await login(client, "dave", "dave12345")
    assert (
        await client.get("/api/admin/stats/overview", headers=auth(user_token))
    ).status_code == 403
