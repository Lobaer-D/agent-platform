import io
import os
import zipfile
from types import SimpleNamespace

from agent_platform.workspace import preparation
from agent_platform.agents.presets import AgentPreset, PresetSkill
from agent_platform.workspace.preparation import WorkspacePreparer
from tests.test_admin_agents import _seed_credential
from tests.test_admin_users import _admin_id, _seed_agent
from tests.test_auth_api import auth, login
from tests.test_presets import _chat_model


class _FakeDb:
    def __init__(self, assignment):
        self._assignment = assignment

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def scalar(self, stmt):
        return self._assignment

    async def get(self, model, key):
        return None


class _FakeStorage:
    def __init__(self, present=True):
        self.present = present

    async def get_session(self, user_id, agent_id, session_id):
        return object() if self.present else None


def _preparer(assignment, *, present=True):
    return WorkspacePreparer(
        session_factory=lambda: _FakeDb(assignment),
        app_state=SimpleNamespace(
            storage=_FakeStorage(present),
            workspace_service=object(),
            skill_hubs={},
        ),
        settings=SimpleNamespace(data_dir="/tmp"),
    )


def _skill_zip() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "SKILL.md",
            "---\nname: demo\ndescription: demo skill\n---\nbody\n",
        )
        archive.writestr("scripts/run.py", "print('ok')\n")
    return buffer.getvalue()


def _stream(data: bytes):
    async def gen():
        yield data

    return gen()


def _local_workspace(session_dir: str, user_root: str):
    async def list_skills(agent_id=None):
        skill_md = os.path.join(session_dir, "skills", agent_id, "demo", "SKILL.md")
        if os.path.isfile(skill_md):
            return [SimpleNamespace(name="demo")]
        return []

    return SimpleNamespace(
        local_dir=session_dir,
        local_user_root=user_root,
        list_skills=list_skills,
    )


def test_installed_skill_names_accepts_directory_name():
    skills = [
        SimpleNamespace(
            name="qf-eco-code",
            dir="/workspace/skills/agent/生态环境法典工具箱",
        )
    ]

    names = preparation._installed_skill_names(skills)

    assert "qf-eco-code" in names
    assert "生态环境法典工具箱" in names


async def test_shared_skill_install_links_one_copy(tmp_path):
    user_root = tmp_path / "user"
    first = user_root / "_default" / "s1"
    second = user_root / "_default" / "s2"
    first.mkdir(parents=True)
    second.mkdir(parents=True)
    data = _skill_zip()

    assert await preparation._install_skill_shared(
        workspace=_local_workspace(str(first), str(user_root)),
        stream=_stream(data),
        fmt="zip",
        name="demo",
        agent_id="agent",
    )
    assert await preparation._install_skill_shared(
        workspace=_local_workspace(str(second), str(user_root)),
        stream=_stream(data),
        fmt="zip",
        name="demo",
        agent_id="agent",
    )

    first_md = first / "skills" / "agent" / "demo" / "SKILL.md"
    second_md = second / "skills" / "agent" / "demo" / "SKILL.md"
    assert first_md.is_file() and second_md.is_file()
    # Hard links share the payload: one copy per user, not per session.
    if hasattr(os, "link"):
        assert first_md.stat().st_ino == second_md.stat().st_ino

    cache = user_root / preparation._SHARED_SKILL_DIR
    versions = [p for p in cache.iterdir() if p.is_dir()]
    assert len(versions) == 1


async def test_shared_skill_install_falls_back_without_local_dir():
    workspace = SimpleNamespace(local_dir="", local_user_root="")

    assert not await preparation._install_skill_shared(
        workspace=workspace,
        stream=_stream(_skill_zip()),
        fmt="zip",
        name="demo",
        agent_id="agent",
    )


async def test_preparer_applies_once_per_session(monkeypatch):
    calls = []

    async def fake_apply(**kwargs):
        calls.append(kwargs)
        return []

    monkeypatch.setattr(preparation, "apply_preset", fake_apply)
    preparer = _preparer(SimpleNamespace(owner_id="owner"))
    workspace = object()

    await preparer.ensure("user", "agent", "session", workspace)
    await preparer.ensure("user", "agent", "session", workspace)

    assert len(calls) == 1
    assert calls[0]["workspace"] is workspace
    assert calls[0]["owner_id"] == "owner"


async def test_preparer_leaves_plain_chat_workspace_cold(monkeypatch):
    """No preset MCPs/skills means no sandbox provisioning."""
    calls = []
    initialized = []

    async def fake_apply(**kwargs):
        calls.append(kwargs)
        return []

    monkeypatch.setattr(preparation, "apply_preset", fake_apply)
    monkeypatch.setattr(
        preparation,
        "load_preset",
        lambda row: SimpleNamespace(mcps=[], skills=[]),
    )
    preparer = _preparer(SimpleNamespace(owner_id="owner"))

    class ColdWorkspace:
        async def ensure_initialized(self):
            initialized.append(True)

    await preparer.ensure("user", "agent", "session", ColdWorkspace())

    assert initialized == []
    assert calls == []


async def test_preparer_initializes_when_preset_has_skills(monkeypatch):
    calls = []
    initialized = []

    async def fake_apply(**kwargs):
        calls.append(kwargs)
        return []

    monkeypatch.setattr(preparation, "apply_preset", fake_apply)
    monkeypatch.setattr(
        preparation,
        "load_preset",
        lambda row: SimpleNamespace(mcps=[], skills=[object()]),
    )
    preparer = _preparer(SimpleNamespace(owner_id="owner"))

    class ColdWorkspace:
        async def ensure_initialized(self):
            initialized.append(True)

    workspace = ColdWorkspace()
    await preparer.ensure("user", "agent", "session", workspace)

    assert initialized == [True]
    assert len(calls) == 1
    assert calls[0]["workspace"] is workspace


class _MemoryBackend:
    def __init__(self):
        self.files = {}

    def join_path(self, path, *parts):
        return "/".join((path, *parts))

    async def read_file(self, path):
        if path not in self.files:
            raise FileNotFoundError(path)
        return self.files[path]

    async def write_file(self, path, data):
        self.files[path] = data


class _MarkerWorkspace:
    workdir = "/workspace"

    def __init__(self):
        self.backend = _MemoryBackend()
        self.initialized = 0

    def get_backend(self):
        return self.backend

    async def ensure_initialized(self):
        self.initialized += 1


def test_preset_digest_hashes_only_workspace_parts():
    first = AgentPreset(skills=[PresetSkill(name="demo")])
    same = AgentPreset(skills=[PresetSkill(name="demo")])
    changed = AgentPreset(skills=[PresetSkill(name="other")])

    assert preparation.preset_digest(first) == preparation.preset_digest(same)
    assert preparation.preset_digest(first) != preparation.preset_digest(
        changed
    )


async def test_preparer_skips_reapply_after_restart(monkeypatch):
    calls = []

    async def fake_apply(**kwargs):
        calls.append(kwargs)
        return []

    monkeypatch.setattr(preparation, "apply_preset", fake_apply)
    monkeypatch.setattr(
        preparation,
        "load_preset",
        lambda row: AgentPreset(skills=[PresetSkill(name="demo")]),
    )
    workspace = _MarkerWorkspace()

    await _preparer(SimpleNamespace(owner_id="owner")).ensure(
        "user", "agent", "session", workspace
    )
    marker = "/workspace/sessions/session/.prepared.json"
    assert marker in workspace.backend.files
    assert len(calls) == 1

    # A new process has an empty in-memory cache but sees the marker.
    await _preparer(SimpleNamespace(owner_id="owner")).ensure(
        "user", "agent", "session", workspace
    )

    assert len(calls) == 1


async def test_preparer_reapplies_when_preset_changes(monkeypatch):
    calls = []
    preset = AgentPreset(skills=[PresetSkill(name="demo")])

    async def fake_apply(**kwargs):
        calls.append(kwargs)
        return []

    monkeypatch.setattr(preparation, "apply_preset", fake_apply)
    monkeypatch.setattr(preparation, "load_preset", lambda row: preset)
    workspace = _MarkerWorkspace()

    await _preparer(SimpleNamespace(owner_id="owner")).ensure(
        "user", "agent", "session", workspace
    )
    preset.skills.append(PresetSkill(name="extra"))
    await _preparer(SimpleNamespace(owner_id="owner")).ensure(
        "user", "agent", "session", workspace
    )

    assert len(calls) == 2


async def test_preparer_does_not_persist_marker_on_warnings(monkeypatch):
    calls = []

    async def fake_apply(**kwargs):
        calls.append(kwargs)
        return ["MCP 启动失败"]

    monkeypatch.setattr(preparation, "apply_preset", fake_apply)
    monkeypatch.setattr(
        preparation,
        "load_preset",
        lambda row: AgentPreset(skills=[PresetSkill(name="demo")]),
    )
    workspace = _MarkerWorkspace()

    await _preparer(SimpleNamespace(owner_id="owner")).ensure(
        "user", "agent", "session", workspace
    )
    assert "/workspace/sessions/session/.prepared.json" not in (
        workspace.backend.files
    )

    # A restart retries the partially failed install.
    await _preparer(SimpleNamespace(owner_id="owner")).ensure(
        "user", "agent", "session", workspace
    )
    assert len(calls) == 2


async def test_preparer_skips_session_that_no_longer_exists(monkeypatch):
    calls = []

    async def fake_apply(**kwargs):
        calls.append(kwargs)
        return []

    monkeypatch.setattr(preparation, "apply_preset", fake_apply)
    preparer = _preparer(SimpleNamespace(owner_id="owner"), present=False)

    await preparer.ensure("user", "agent", "session", object())

    assert calls == []


async def test_preparer_skips_session_without_platform_assignment(
    monkeypatch,
):
    calls = []

    async def fake_apply(**kwargs):
        calls.append(kwargs)
        return []

    monkeypatch.setattr(preparation, "apply_preset", fake_apply)
    preparer = _preparer(None)

    await preparer.ensure("user", "agent", "session", object())

    assert calls == []


async def test_session_creation_does_not_touch_the_workspace(
    client, app, monkeypatch
):
    """Creating a session must return before any sandbox/workspace work."""
    token = await login(client)
    admin_id = await _admin_id(app)
    agent_id = await _seed_agent(app, admin_id, "Lazy")
    credential_id = await _seed_credential(app, admin_id)

    saved = await client.put(
        f"/api/admin/agents/{agent_id}/preset?owner_id={admin_id}",
        headers=auth(token),
        json={"chat_model_config": _chat_model(credential_id)},
    )
    assert saved.status_code == 200, saved.text

    created = await client.post(
        "/api/admin/users",
        headers=auth(token),
        json={"username": "lazy", "password": "lazy123"},
    )
    user_id = created.json()["id"]
    await client.put(
        f"/api/admin/users/{user_id}/agents",
        headers=auth(token),
        json={"agents": [{"owner_id": admin_id, "agent_id": agent_id}]},
    )
    user_token = await login(client, "lazy", "lazy123")

    async def fail(*args, **kwargs):
        raise AssertionError("session creation provisioned the workspace")

    monkeypatch.setattr(
        app.state.workspace_manager,
        "get_workspace",
        fail,
    )

    response = await client.post(
        f"/api/agents/{agent_id}/sessions",
        headers=auth(user_token),
    )

    assert response.status_code == 201, response.text
    assert response.json()["warnings"] == []
