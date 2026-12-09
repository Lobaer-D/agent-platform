from datetime import timedelta
from pathlib import Path

from sqlalchemy import select

from agent_platform.db.models import AuditLog, PlatformSpace, utcnow
from agent_platform.spaces.service import space_dir
from tests.test_admin_agents import _seed_credential
from tests.test_admin_users import _admin_id, _seed_agent
from tests.test_auth_api import auth, login


async def _setup(client, app, username: str = "bob"):
    """Seed an admin-owned agent bound to a fresh user."""
    admin_token = await login(client)
    admin_id = await _admin_id(app)
    agent_id = await _seed_agent(app, admin_id, "Spaces")
    credential_id = await _seed_credential(app, admin_id)

    bound = await client.put(
        f"/api/admin/agents/{agent_id}/model?owner_id={admin_id}",
        headers=auth(admin_token),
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
        headers=auth(admin_token),
        json={"username": username, "password": f"{username}123"},
    )
    assert created.status_code == 201, created.text
    user_id = created.json()["id"]

    assigned = await client.put(
        f"/api/admin/users/{user_id}/agents",
        headers=auth(admin_token),
        json={"agents": [{"owner_id": admin_id, "agent_id": agent_id}]},
    )
    assert assigned.status_code == 200, assigned.text

    user_token = await login(client, username, f"{username}123")
    return admin_token, user_token, user_id, agent_id


async def test_create_list_rename_delete_space(client, app):
    _, token, user_id, agent_id = await _setup(client, app)

    created = await client.post(
        f"/api/agents/{agent_id}/spaces",
        headers=auth(token),
        json={"name": "项目 A"},
    )
    assert created.status_code == 201, created.text
    space = created.json()
    assert space["name"] == "项目 A"
    assert space["session_count"] == 0
    assert space["auto_created"] is False
    assert space_dir(app.state.settings, user_id, space["id"]).is_dir()

    listed = await client.get(
        f"/api/agents/{agent_id}/spaces",
        headers=auth(token),
    )
    assert listed.status_code == 200, listed.text
    assert [s["id"] for s in listed.json()["items"]] == [space["id"]]

    renamed = await client.patch(
        f"/api/agents/{agent_id}/spaces/{space['id']}",
        headers=auth(token),
        json={"name": "项目 B"},
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name"] == "项目 B"

    deleted = await client.delete(
        f"/api/agents/{agent_id}/spaces/{space['id']}",
        headers=auth(token),
    )
    assert deleted.status_code == 204, deleted.text

    listed = await client.get(
        f"/api/agents/{agent_id}/spaces",
        headers=auth(token),
    )
    assert listed.json()["items"] == []


async def test_delete_space_with_files_is_rejected(client, app):
    _, token, user_id, agent_id = await _setup(client, app)
    space = (
        await client.post(
            f"/api/agents/{agent_id}/spaces",
            headers=auth(token),
            json={"name": "有文件"},
        )
    ).json()

    root = space_dir(app.state.settings, user_id, space["id"])
    root.mkdir(parents=True, exist_ok=True)
    (root / "notes.txt").write_text("hello", encoding="utf-8")

    deleted = await client.delete(
        f"/api/agents/{agent_id}/spaces/{space['id']}",
        headers=auth(token),
    )
    assert deleted.status_code == 409, deleted.text
    assert "文件" in deleted.json()["detail"]


async def test_auto_created_empty_space_is_cleaned_on_list(client, app):
    _, token, user_id, agent_id = await _setup(client, app)
    stale = utcnow() - timedelta(minutes=15)
    async with app.state.platform_session_factory() as session:
        session.add(
            PlatformSpace(
                id="e" * 32,
                user_id=user_id,
                agent_id=agent_id,
                name="临时空间",
                auto_created=True,
                created_at=stale,
                updated_at=stale,
            )
        )
        await session.commit()

    listed = await client.get(
        f"/api/agents/{agent_id}/spaces",
        headers=auth(token),
    )
    assert listed.status_code == 200, listed.text
    assert listed.json()["items"] == []

    async with app.state.platform_session_factory() as session:
        assert await session.get(PlatformSpace, "e" * 32) is None


async def test_space_id_is_not_accessible_by_another_user(client, app):
    _, bob_token, _, agent_id = await _setup(client, app, "bob")
    space = (
        await client.post(
            f"/api/agents/{agent_id}/spaces",
            headers=auth(bob_token),
            json={"name": "bob 的空间"},
        )
    ).json()

    carol_token, _, _ = await _add_user(client, app, "carol", agent_id)
    denied = await client.patch(
        f"/api/agents/{agent_id}/spaces/{space['id']}",
        headers=auth(carol_token),
        json={"name": "偷改"},
    )
    assert denied.status_code == 404, denied.text


async def _add_user(client, app, username: str, agent_id: str):
    admin_token = await login(client)
    admin_id = await _admin_id(app)
    created = await client.post(
        "/api/admin/users",
        headers=auth(admin_token),
        json={"username": username, "password": f"{username}123"},
    )
    user_id = created.json()["id"]
    await client.put(
        f"/api/admin/users/{user_id}/agents",
        headers=auth(admin_token),
        json={"agents": [{"owner_id": admin_id, "agent_id": agent_id}]},
    )
    return await login(client, username, f"{username}123"), user_id, agent_id


async def test_recent_auto_created_space_is_not_cleaned(client, app):
    _, token, user_id, agent_id = await _setup(client, app)
    async with app.state.platform_session_factory() as session:
        session.add(
            PlatformSpace(
                id="f" * 32,
                user_id=user_id,
                agent_id=agent_id,
                name="新临时空间",
                auto_created=True,
            )
        )
        await session.commit()

    listed = await client.get(
        f"/api/agents/{agent_id}/spaces",
        headers=auth(token),
    )
    assert listed.status_code == 200, listed.text
    # Auto-created spaces are no longer listed...
    assert listed.json()["items"] == []

    # ...but a recent one is not cleaned up yet.
    async with app.state.platform_session_factory() as session:
        assert await session.get(PlatformSpace, "f" * 32) is not None


async def _create_session(client, token, agent_id, space_id=None):
    body = {} if space_id is None else {"space_id": space_id}
    return await client.post(
        f"/api/agents/{agent_id}/sessions",
        headers=auth(token),
        json=body,
    )


async def test_create_session_in_explicit_space(client, app):
    _, token, user_id, agent_id = await _setup(client, app)
    space = (
        await client.post(
            f"/api/agents/{agent_id}/spaces",
            headers=auth(token),
            json={"name": "项目"},
        )
    ).json()

    created = await _create_session(client, token, agent_id, space["id"])
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["space_id"] == space["id"]

    records = await app.state.storage.list_sessions(user_id, agent_id)
    record = next(r for r in records if r.id == body["session_id"])
    assert record.config.workspace_id == space["id"]
    assert space_dir(app.state.settings, user_id, space["id"]).is_dir()


async def test_create_session_without_space_is_temporary_and_isolated(
    client, app
):
    _, token, user_id, agent_id = await _setup(client, app)

    created = await _create_session(client, token, agent_id)
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["space_id"] is None

    # No space record is created for a temporary session.
    listed = await client.get(
        f"/api/agents/{agent_id}/spaces",
        headers=auth(token),
    )
    assert listed.json()["items"] == []

    records = await app.state.storage.list_sessions(user_id, agent_id)
    record = next(r for r in records if r.id == body["session_id"])
    workspace_id = record.config.workspace_id
    assert workspace_id == f"tmp_{body['session_id']}"

    # The workspace is nested under the shared default directory, not a
    # top-level space directory.
    workspace = await app.state.workspace_manager.get_workspace(
        user_id,
        agent_id,
        body["session_id"],
        workspace_id,
    )
    default_dir = Path(app.state.settings.workspace_dir) / user_id / "_default"
    assert Path(workspace.workdir).resolve() == (
        default_dir / body["session_id"]
    ).resolve()
    assert Path(workspace.workdir).is_dir()
    assert not (
        Path(app.state.settings.workspace_dir) / user_id / workspace_id
    ).exists()


async def test_per_user_isolation_shares_temporary_workspace(client, app):
    _, token, user_id, agent_id = await _setup(client, app)
    app.state.settings.sandbox_backend = "opensandbox"
    app.state.settings.sandbox_isolation = "per_user"

    first = (await _create_session(client, token, agent_id)).json()
    second = (await _create_session(client, token, agent_id)).json()

    records = await app.state.storage.list_sessions(user_id, agent_id)
    by_id = {r.id: r for r in records}
    assert by_id[first["session_id"]].config.workspace_id == "_shared"
    assert by_id[second["session_id"]].config.workspace_id == "_shared"

    # Explicit spaces remain independent even in per-user mode.
    space = (
        await client.post(
            f"/api/agents/{agent_id}/spaces",
            headers=auth(token),
            json={"name": "独立空间"},
        )
    ).json()
    in_space = (
        await _create_session(client, token, agent_id, space["id"])
    ).json()
    records = await app.state.storage.list_sessions(user_id, agent_id)
    by_id = {r.id: r for r in records}
    assert by_id[in_space["session_id"]].config.workspace_id == space["id"]


async def test_per_user_session_creation_schedules_prewarm(client, app):
    _, token, user_id, agent_id = await _setup(client, app)
    app.state.settings.sandbox_backend = "opensandbox"
    app.state.settings.sandbox_isolation = "per_user"
    calls = []
    app.state.workspace_manager.schedule_prewarm = (
        lambda **kwargs: calls.append(kwargs)
    )

    created = (await _create_session(client, token, agent_id)).json()

    assert len(calls) == 1
    assert calls[0] == {
        "user_id": user_id,
        "agent_id": agent_id,
        "session_id": created["session_id"],
        "workspace_id": "_shared",
    }


async def test_file_browsing_is_confined_to_the_user_directory(client, app):
    _, token, user_id, agent_id = await _setup(client, app)
    created = (await _create_session(client, token, agent_id)).json()
    params = {"agent_id": agent_id, "session_id": created["session_id"]}

    root = await client.get(
        "/workspace/directories",
        headers=auth(token),
        params=params,
    )
    assert root.status_code == 200, root.text
    root_path = Path(root.json()["path"])
    workspace_root = Path(app.state.settings.workspace_dir)
    user_root = workspace_root / user_id
    assert root_path.resolve() == (
        user_root / "_default" / created["session_id"]
    ).resolve()

    # Browsing up to the user's own directory is allowed.
    for path in ("..", str(root_path.parent), str(user_root)):
        allowed = await client.get(
            "/workspace/directories",
            headers=auth(token),
            params={**params, "path": path},
        )
        assert allowed.status_code == 200, (path, allowed.text)

    # Anything above the user directory is denied.
    for escape in (
        "../../..",
        str(user_root.parent),
        str(Path.home()),
    ):
        denied = await client.get(
            "/workspace/directories",
            headers=auth(token),
            params={**params, "path": escape},
        )
        assert denied.status_code == 403, (escape, denied.text)

    denied_read = await client.get(
        "/workspace/files",
        headers=auth(token),
        params={**params, "path": "../../../../outside.txt"},
    )
    assert denied_read.status_code == 403, denied_read.text

    # A sibling workspace of the same user is reachable...
    space = (
        await client.post(
            f"/api/agents/{agent_id}/spaces",
            headers=auth(token),
            json={"name": "兄弟空间"},
        )
    ).json()
    sibling = await client.get(
        "/workspace/directories",
        headers=auth(token),
        params={
            **params,
            "path": str(space_dir(app.state.settings, user_id, space["id"])),
        },
    )
    assert sibling.status_code == 200, sibling.text

    # ...but another user's directory is not.
    _, carol_id, _ = await _add_user(client, app, "carol", agent_id)
    denied_user = await client.get(
        "/workspace/directories",
        headers=auth(token),
        params={**params, "path": str(workspace_root / carol_id)},
    )
    assert denied_user.status_code == 403, denied_user.text


async def test_space_sessions_share_the_space_workspace(client, app):
    _, token, user_id, agent_id = await _setup(client, app)
    space = (
        await client.post(
            f"/api/agents/{agent_id}/spaces",
            headers=auth(token),
            json={"name": "共享空间"},
        )
    ).json()
    first = (
        await _create_session(client, token, agent_id, space["id"])
    ).json()
    second = (
        await _create_session(client, token, agent_id, space["id"])
    ).json()

    (space_dir(app.state.settings, user_id, space["id"]) / "shared.txt").write_text(
        "hello", encoding="utf-8"
    )

    for created in (first, second):
        listing = await client.get(
            "/workspace/directories",
            headers=auth(token),
            params={
                "agent_id": agent_id,
                "session_id": created["session_id"],
            },
        )
        assert listing.status_code == 200, listing.text
        names = {entry["name"] for entry in listing.json()["entries"]}
        assert "shared.txt" in names


async def test_temporary_sessions_do_not_share_workspace(client, app):
    _, token, user_id, agent_id = await _setup(client, app)

    first = (await _create_session(client, token, agent_id)).json()
    second = (await _create_session(client, token, agent_id)).json()

    records = await app.state.storage.list_sessions(user_id, agent_id)
    by_id = {r.id: r for r in records}
    first_workspace = await app.state.workspace_manager.get_workspace(
        user_id,
        agent_id,
        first["session_id"],
        by_id[first["session_id"]].config.workspace_id,
    )
    second_workspace = await app.state.workspace_manager.get_workspace(
        user_id,
        agent_id,
        second["session_id"],
        by_id[second["session_id"]].config.workspace_id,
    )

    assert Path(first_workspace.workdir) != Path(second_workspace.workdir)
    (Path(first_workspace.workdir) / "only-mine.txt").write_text(
        "secret", encoding="utf-8"
    )
    assert not (Path(second_workspace.workdir) / "only-mine.txt").exists()


async def test_cannot_create_session_in_another_users_space(client, app):
    _, bob_token, _, agent_id = await _setup(client, app, "bob")
    space = (
        await client.post(
            f"/api/agents/{agent_id}/spaces",
            headers=auth(bob_token),
            json={"name": "bob"},
        )
    ).json()

    carol_token, _, _ = await _add_user(client, app, "carol", agent_id)
    denied = await _create_session(client, carol_token, agent_id, space["id"])
    assert denied.status_code == 404, denied.text


async def test_delete_space_with_sessions_is_rejected(client, app):
    _, token, _, agent_id = await _setup(client, app)
    space = (
        await client.post(
            f"/api/agents/{agent_id}/spaces",
            headers=auth(token),
            json={"name": "有会话"},
        )
    ).json()

    created = await _create_session(client, token, agent_id, space["id"])
    assert created.status_code == 201, created.text

    deleted = await client.delete(
        f"/api/agents/{agent_id}/spaces/{space['id']}",
        headers=auth(token),
    )
    assert deleted.status_code == 409, deleted.text
    assert "会话" in deleted.json()["detail"]


async def test_non_admin_cannot_set_workspace_id_on_raw_session_create(
    client, app
):
    _, token, _, _ = await _setup(client, app)

    denied = await client.post(
        "/sessions/",
        headers=auth(token),
        json={"workspace_id": "../escape"},
    )
    assert denied.status_code == 403, denied.text
    assert "工作空间" in denied.json()["detail"]

    # A body without ``workspace_id`` still reaches the upstream route;
    # it may fail validation there, but the middleware must not deny it.
    passed = await client.post("/sessions/", headers=auth(token), json={})
    assert passed.status_code != 403, passed.text


async def _space_audits(app, action, resource_id):
    async with app.state.platform_session_factory() as session:
        return (
            (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.action == action,
                        AuditLog.resource_id == resource_id,
                    )
                )
            ).scalars().all()
        )


async def test_space_create_rename_delete_are_audited(client, app):
    _, token, user_id, agent_id = await _setup(client, app)

    created = await client.post(
        f"/api/agents/{agent_id}/spaces",
        headers=auth(token),
        json={"name": "审计空间"},
    )
    assert created.status_code == 201, created.text
    space_id = created.json()["id"]

    rows = await _space_audits(app, "space.create", space_id)
    assert len(rows) == 1
    assert rows[0].user_id == user_id
    assert rows[0].detail["agent_id"] == agent_id
    assert rows[0].detail["name"] == "审计空间"

    renamed = await client.patch(
        f"/api/agents/{agent_id}/spaces/{space_id}",
        headers=auth(token),
        json={"name": "改名后"},
    )
    assert renamed.status_code == 200, renamed.text

    rows = await _space_audits(app, "space.rename", space_id)
    assert len(rows) == 1
    assert rows[0].detail["agent_id"] == agent_id
    assert rows[0].detail["name"] == "改名后"

    deleted = await client.delete(
        f"/api/agents/{agent_id}/spaces/{space_id}",
        headers=auth(token),
    )
    assert deleted.status_code == 204, deleted.text

    rows = await _space_audits(app, "space.delete", space_id)
    assert len(rows) == 1
    assert rows[0].detail["agent_id"] == agent_id
    assert rows[0].detail["name"] == "改名后"


async def test_workspace_download_token_authenticates_without_bearer(
    client, app
):
    _, token, _, agent_id = await _setup(client, app)
    created = (await _create_session(client, token, agent_id)).json()
    params = {"agent_id": agent_id, "session_id": created["session_id"]}
    root = await client.get(
        "/workspace/directories", headers=auth(token), params=params
    )
    assert root.status_code == 200, root.text
    target = Path(root.json()["path"]) / "report.html"
    target.write_text("<h1>ok</h1>", encoding="utf-8")

    minted = await client.post(
        "/workspace/files/download-token",
        headers=auth(token),
        params={**params, "path": str(target)},
    )
    assert minted.status_code == 200, minted.text

    # A browser navigation carries no Authorization header: the signed
    # token in the query string is the credential.
    download = await client.get(
        "/workspace/files",
        params={
            **params,
            "path": str(target),
            "download": "true",
            "token": minted.json()["token"],
        },
    )
    assert download.status_code == 200, download.text
    assert download.text == "<h1>ok</h1>"
    assert "attachment" in download.headers["content-disposition"]
