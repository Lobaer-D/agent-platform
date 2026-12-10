import io
import os
import zipfile
from contextlib import asynccontextmanager

from agentscope.message import TextBlock, ToolResultState

from agent_platform.api import admin_market
from tests.test_admin_users import _admin_id, _seed_agent
from tests.test_auth_api import auth, login


def _skill_zip() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("demo/SKILL.md", "# Demo Skill\n")
    return buffer.getvalue()


def _mcp_payload(name: str = "filesystem") -> dict:
    return {
        "name": name,
        "description": "本地文件系统",
        "config": {
            "name": name,
            "is_stateful": True,
            "mcp_config": {
                "type": "stdio_mcp",
                "command": "npx",
                "args": ["-y", "@modelcontextprotocol/server-filesystem", "."],
            },
        },
    }


async def test_market_mcp_add_list_duplicate_and_bind(client, app):
    token = await login(client)
    admin_id = await _admin_id(app)
    agent_id = await _seed_agent(app, admin_id, "Writer")

    created = await client.post(
        "/api/admin/market/mcps",
        headers=auth(token),
        json=_mcp_payload(),
    )
    assert created.status_code == 201, created.text
    market_id = created.json()["mcp"]["id"]

    duplicate = await client.post(
        "/api/admin/market/mcps",
        headers=auth(token),
        json=_mcp_payload(),
    )
    assert duplicate.status_code == 409

    listed = await client.get("/api/admin/market/mcps", headers=auth(token))
    assert [item["name"] for item in listed.json()["items"]] == ["filesystem"]

    bound = await client.post(
        f"/api/admin/agents/{agent_id}/mcps/from-market"
        f"?owner_id={admin_id}",
        headers=auth(token),
        json={"market_id": market_id},
    )
    assert bound.status_code == 200, bound.text

    preset = await client.get(
        f"/api/admin/agents/{agent_id}/preset?owner_id={admin_id}",
        headers=auth(token),
    )
    assert [mcp["name"] for mcp in preset.json()["preset"]["mcps"]] == [
        "filesystem"
    ]

    # Removing the market entry must not unbind the agent.
    removed = await client.delete(
        f"/api/admin/market/mcps/{market_id}",
        headers=auth(token),
    )
    assert removed.status_code == 200
    preset = await client.get(
        f"/api/admin/agents/{agent_id}/preset?owner_id={admin_id}",
        headers=auth(token),
    )
    assert [mcp["name"] for mcp in preset.json()["preset"]["mcps"]] == [
        "filesystem"
    ]


async def test_market_skill_upload_and_bind_copies_archive(client, app):
    token = await login(client)
    admin_id = await _admin_id(app)
    agent_id = await _seed_agent(app, admin_id, "Writer")

    uploaded = await client.post(
        "/api/admin/market/skills/upload",
        headers=auth(token),
        data={"name": "demo", "description": "演示技能"},
        files={"file": ("demo.zip", _skill_zip(), "application/zip")},
    )
    assert uploaded.status_code == 201, uploaded.text
    market_id = uploaded.json()["skill"]["id"]

    listed = await client.get(
        "/api/admin/market/skills",
        headers=auth(token),
    )
    assert [item["name"] for item in listed.json()["items"]] == ["demo"]

    bound = await client.post(
        f"/api/admin/agents/{agent_id}/skills/from-market"
        f"?owner_id={admin_id}",
        headers=auth(token),
        json={"market_id": market_id},
    )
    assert bound.status_code == 200, bound.text
    assert bound.json()["skill"]["source"] == "market"

    preset = await client.get(
        f"/api/admin/agents/{agent_id}/preset?owner_id={admin_id}",
        headers=auth(token),
    )
    skill = preset.json()["preset"]["skills"][0]
    assert skill["name"] == "demo"
    archive = app.state.settings.data_dir + "/" + skill["archive_path"]
    assert os.path.isfile(archive)

    # Deleting the market entry leaves the agent's copy intact.
    removed = await client.delete(
        f"/api/admin/market/skills/{market_id}",
        headers=auth(token),
    )
    assert removed.status_code == 200
    assert os.path.isfile(archive)


async def test_market_requires_admin(client, app):
    token = await login(client)
    created = await client.post(
        "/api/admin/users",
        headers=auth(token),
        json={"username": "dave", "password": "dave123"},
    )
    assert created.status_code == 201, created.text
    user_token = await login(client, "dave", "dave123")

    response = await client.get(
        "/api/admin/market/mcps",
        headers=auth(user_token),
    )
    assert response.status_code == 403


async def test_market_binding_records_market_references(client, app):
    token = await login(client)
    admin_id = await _admin_id(app)
    agent_id = await _seed_agent(app, admin_id, "Writer")

    mcp = await client.post(
        "/api/admin/market/mcps",
        headers=auth(token),
        json=_mcp_payload(),
    )
    assert mcp.status_code == 201, mcp.text
    mcp_id = mcp.json()["mcp"]["id"]
    bound_mcp = await client.post(
        f"/api/admin/agents/{agent_id}/mcps/from-market?owner_id={admin_id}",
        headers=auth(token),
        json={"market_id": mcp_id},
    )
    assert bound_mcp.status_code == 200, bound_mcp.text

    skill = await client.post(
        "/api/admin/market/skills/upload",
        headers=auth(token),
        data={"name": "demo", "description": ""},
        files={"file": ("demo.zip", _skill_zip(), "application/zip")},
    )
    assert skill.status_code == 201, skill.text
    skill_id = skill.json()["skill"]["id"]
    bound_skill = await client.post(
        f"/api/admin/agents/{agent_id}/skills/from-market?owner_id={admin_id}",
        headers=auth(token),
        json={"market_id": skill_id},
    )
    assert bound_skill.status_code == 200, bound_skill.text

    preset = (
        await client.get(
            f"/api/admin/agents/{agent_id}/preset?owner_id={admin_id}",
            headers=auth(token),
        )
    ).json()["preset"]
    assert preset["mcp_market_refs"] == {"filesystem": mcp_id}
    assert preset["skills"][0]["market_id"] == skill_id


async def test_remove_market_mcp_clears_market_reference(client, app):
    token = await login(client)
    admin_id = await _admin_id(app)
    agent_id = await _seed_agent(app, admin_id, "Writer")

    mcp = await client.post(
        "/api/admin/market/mcps",
        headers=auth(token),
        json=_mcp_payload(),
    )
    assert mcp.status_code == 201, mcp.text
    mcp_id = mcp.json()["mcp"]["id"]
    bound = await client.post(
        f"/api/admin/agents/{agent_id}/mcps/from-market?owner_id={admin_id}",
        headers=auth(token),
        json={"market_id": mcp_id},
    )
    assert bound.status_code == 200, bound.text

    removed = await client.delete(
        f"/api/admin/agents/{agent_id}/mcps/filesystem?owner_id={admin_id}",
        headers=auth(token),
    )
    assert removed.status_code == 200, removed.text

    preset = (
        await client.get(
            f"/api/admin/agents/{agent_id}/preset?owner_id={admin_id}",
            headers=auth(token),
        )
    ).json()["preset"]
    assert preset["mcp_market_refs"] == {}


async def test_preset_save_preserves_market_references(client, app):
    token = await login(client)
    admin_id = await _admin_id(app)
    agent_id = await _seed_agent(app, admin_id, "Writer")

    mcp = await client.post(
        "/api/admin/market/mcps",
        headers=auth(token),
        json=_mcp_payload(),
    )
    assert mcp.status_code == 201, mcp.text
    mcp_id = mcp.json()["mcp"]["id"]
    bound_mcp = await client.post(
        f"/api/admin/agents/{agent_id}/mcps/from-market?owner_id={admin_id}",
        headers=auth(token),
        json={"market_id": mcp_id, "name": "renamed"},
    )
    assert bound_mcp.status_code == 200, bound_mcp.text

    skill = await client.post(
        "/api/admin/market/skills/upload",
        headers=auth(token),
        data={"name": "demo", "description": ""},
        files={"file": ("demo.zip", _skill_zip(), "application/zip")},
    )
    assert skill.status_code == 201, skill.text
    skill_id = skill.json()["skill"]["id"]
    bound_skill = await client.post(
        f"/api/admin/agents/{agent_id}/skills/from-market?owner_id={admin_id}",
        headers=auth(token),
        json={"market_id": skill_id},
    )
    assert bound_skill.status_code == 200, bound_skill.text

    stored = (
        await client.get(
            f"/api/admin/agents/{agent_id}/preset?owner_id={admin_id}",
            headers=auth(token),
        )
    ).json()["preset"]

    # The config drawer saves mcps and skills but not the market refs.
    payload = dict(stored)
    payload.pop("mcp_market_refs")
    payload["skills"] = [
        {key: value for key, value in skill.items() if key != "market_id"}
        for skill in stored["skills"]
    ]
    saved = await client.put(
        f"/api/admin/agents/{agent_id}/preset?owner_id={admin_id}",
        headers=auth(token),
        json=payload,
    )
    assert saved.status_code == 200, saved.text

    preset = (
        await client.get(
            f"/api/admin/agents/{agent_id}/preset?owner_id={admin_id}",
            headers=auth(token),
        )
    ).json()["preset"]
    assert preset["mcp_market_refs"] == {"renamed": mcp_id}
    assert preset["skills"][0]["market_id"] == skill_id


class _FakeTool:
    name = "echo"
    description = "回显"
    input_schema = {
        "type": "object",
        "properties": {"text": {"type": "string"}},
        "required": ["text"],
    }
    annotations = None

    async def __call__(self, **kwargs):
        class Chunk:
            state = ToolResultState.SUCCESS
            content = [TextBlock(text=kwargs.get("text", ""))]

        return Chunk()


class _FakeMCPClient:
    execution_timeout = 5

    async def list_raw_tools(self):
        return [_FakeTool()]

    async def get_tool(self, name):
        assert name == "echo"
        return _FakeTool()


@asynccontextmanager
async def _fake_session(config):
    yield _FakeMCPClient()


async def test_mcp_detail_edit_tools_and_call(client, app, monkeypatch):
    monkeypatch.setattr(admin_market, "_mcp_session", _fake_session)
    token = await login(client)
    created = await client.post(
        "/api/admin/market/mcps",
        headers=auth(token),
        json=_mcp_payload(),
    )
    market_id = created.json()["mcp"]["id"]

    detail = await client.get(
        f"/api/admin/market/mcps/{market_id}", headers=auth(token)
    )
    assert detail.status_code == 200
    assert detail.json()["mcp"]["name"] == "filesystem"

    tools = await client.get(
        f"/api/admin/market/mcps/{market_id}/tools", headers=auth(token)
    )
    assert tools.json()["error"] is None
    assert tools.json()["tools"][0]["name"] == "echo"

    called = await client.post(
        f"/api/admin/market/mcps/{market_id}/tools/echo/call",
        headers=auth(token),
        json={"arguments": {"text": "hello"}},
    )
    assert called.json()["ok"] is True
    assert called.json()["content"][0]["text"] == "hello"

    edited = await client.put(
        f"/api/admin/market/mcps/{market_id}",
        headers=auth(token),
        json={"name": "filesystem2", "description": "新描述"},
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["mcp"]["name"] == "filesystem2"
    assert edited.json()["mcp"]["config"]["name"] == "filesystem2"


def test_skill_matches_ignores_direct_upload_fallback():
    from agent_platform.agents.presets import AgentPreset, PresetSkill
    from agent_platform.db.models import MarketSkill

    market = MarketSkill(id="market-1", name="demo", source="upload")
    direct = AgentPreset(
        skills=[PresetSkill(name="demo", source="upload", market_id="")]
    )
    assert admin_market._skill_matches(direct, market) == []

    # The name fallback still applies to non-upload presets.
    hub = AgentPreset(
        skills=[PresetSkill(name="demo", source="hub", market_id="")]
    )
    assert admin_market._skill_matches(hub, market) == hub.skills


async def test_market_mcp_rename_rejects_invalid_name(client):
    token = await login(client)
    created = await client.post(
        "/api/admin/market/mcps",
        headers=auth(token),
        json=_mcp_payload(),
    )
    assert created.status_code == 201, created.text
    market_id = created.json()["mcp"]["id"]

    renamed = await client.put(
        f"/api/admin/market/mcps/{market_id}",
        headers=auth(token),
        json={"name": "my mcp"},
    )
    assert renamed.status_code == 400, renamed.text


async def test_mcp_sync_updates_bound_agents(client, app):
    token = await login(client)
    admin_id = await _admin_id(app)
    agent_id = await _seed_agent(app, admin_id, "Writer")
    created = await client.post(
        "/api/admin/market/mcps",
        headers=auth(token),
        json=_mcp_payload(),
    )
    market_id = created.json()["mcp"]["id"]
    await client.post(
        f"/api/admin/agents/{agent_id}/mcps/from-market?owner_id={admin_id}",
        headers=auth(token),
        json={"market_id": market_id},
    )
    await client.put(
        f"/api/admin/market/mcps/{market_id}",
        headers=auth(token),
        json={"description": "updated"},
    )

    synced = await client.post(
        f"/api/admin/market/mcps/{market_id}/sync", headers=auth(token)
    )
    assert synced.status_code == 200
    assert synced.json()["updated_agents"] == 1
    assert synced.json()["updated_mcps"] == 1


def _skill_zip_v2() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("demo/SKILL.md", "# Demo Skill v2\n")
        archive.writestr("demo/scripts/run.py", "print('v2')\n")
        archive.writestr("demo/logo.bin", b"\x00\x01\x02")
    return buffer.getvalue()


async def test_skill_detail_files_preview_and_reupload(client, app):
    token = await login(client)
    uploaded = await client.post(
        "/api/admin/market/skills/upload",
        headers=auth(token),
        data={"name": "demo", "description": ""},
        files={"file": ("demo.zip", _skill_zip_v2(), "application/zip")},
    )
    skill_id = uploaded.json()["skill"]["id"]

    detail = await client.get(
        f"/api/admin/market/skills/{skill_id}", headers=auth(token)
    )
    assert detail.status_code == 200
    assert detail.json()["skill"]["archive_size"] > 0

    files = await client.get(
        f"/api/admin/market/skills/{skill_id}/files", headers=auth(token)
    )
    paths = [item["path"] for item in files.json()["files"]]
    assert "demo/SKILL.md" in paths
    assert "demo/scripts/run.py" in paths

    text = await client.get(
        f"/api/admin/market/skills/{skill_id}/file",
        headers=auth(token),
        params={"path": "demo/SKILL.md"},
    )
    assert text.json()["content"] == "# Demo Skill v2\n"
    assert text.json()["binary"] is False

    binary = await client.get(
        f"/api/admin/market/skills/{skill_id}/file",
        headers=auth(token),
        params={"path": "demo/logo.bin"},
    )
    assert binary.json()["binary"] is True

    traversal = await client.get(
        f"/api/admin/market/skills/{skill_id}/file",
        headers=auth(token),
        params={"path": "../secret.txt"},
    )
    assert traversal.status_code == 400

    reuploaded = await client.post(
        f"/api/admin/market/skills/{skill_id}/reupload",
        headers=auth(token),
        files={"file": ("demo2.zip", _skill_zip(), "application/zip")},
    )
    assert reuploaded.status_code == 200, reuploaded.text
    text = await client.get(
        f"/api/admin/market/skills/{skill_id}/file",
        headers=auth(token),
        params={"path": "demo/SKILL.md"},
    )
    assert text.json()["content"] == "# Demo Skill\n"


async def test_skill_reupload_rejects_hub_source(client, app):
    token = await login(client)
    uploaded = await client.post(
        "/api/admin/market/skills/upload",
        headers=auth(token),
        data={"name": "demo", "description": ""},
        files={"file": ("demo.zip", _skill_zip(), "application/zip")},
    )
    skill_id = uploaded.json()["skill"]["id"]
    async with app.state.platform_session_factory() as session:
        from agent_platform.db.models import MarketSkill

        row = await session.get(MarketSkill, skill_id)
        row.source = "hub"
        await session.commit()

    response = await client.post(
        f"/api/admin/market/skills/{skill_id}/reupload",
        headers=auth(token),
        files={"file": ("demo.zip", _skill_zip(), "application/zip")},
    )
    assert response.status_code == 400


async def test_skill_sync_copies_new_archive(client, app):
    token = await login(client)
    admin_id = await _admin_id(app)
    agent_id = await _seed_agent(app, admin_id, "Writer")
    uploaded = await client.post(
        "/api/admin/market/skills/upload",
        headers=auth(token),
        data={"name": "demo", "description": ""},
        files={"file": ("demo.zip", _skill_zip(), "application/zip")},
    )
    skill_id = uploaded.json()["skill"]["id"]
    await client.post(
        f"/api/admin/agents/{agent_id}/skills/from-market?owner_id={admin_id}",
        headers=auth(token),
        json={"market_id": skill_id},
    )
    await client.post(
        f"/api/admin/market/skills/{skill_id}/reupload",
        headers=auth(token),
        files={"file": ("demo2.zip", _skill_zip_v2(), "application/zip")},
    )

    synced = await client.post(
        f"/api/admin/market/skills/{skill_id}/sync", headers=auth(token)
    )
    assert synced.status_code == 200
    assert synced.json()["updated_agents"] == 1
    assert synced.json()["updated_skills"] == 1

    preset = (
        await client.get(
            f"/api/admin/agents/{agent_id}/preset?owner_id={admin_id}",
            headers=auth(token),
        )
    ).json()["preset"]
    archive = (
        app.state.settings.data_dir + "/" + preset["skills"][0]["archive_path"]
    )
    with zipfile.ZipFile(archive) as zf:
        assert "# Demo Skill v2" in zf.read("demo/SKILL.md").decode()
