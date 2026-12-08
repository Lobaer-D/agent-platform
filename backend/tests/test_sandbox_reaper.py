import os
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from agent_platform.workspace.sandbox.reaper import SandboxReaper
from agentscope.workspace._opensandbox._constants import (
    METADATA_WORKSPACE_ID_KEY,
)


class _FakeManager:
    def __init__(self):
        self.purged = []

    async def purge(self, workspace_id):
        self.purged.append(workspace_id)

    def _connection_config(self):
        return None


def _reaper(tmp_path, manager, **overrides):
    return SandboxReaper(
        workspace_manager=manager,
        storage=None,
        session_factory=None,
        workspace_root=str(tmp_path / "workspaces"),
        retention_seconds=7 * 86400,
        **overrides,
    )


def _old(path, days=8):
    stamp = time.time() - days * 86400
    os.utime(path, (stamp, stamp))


async def test_reap_directories_removes_stale_temp(tmp_path):
    root = tmp_path / "workspaces" / "user" / "_default"
    session_dir = root / "session-1"
    session_dir.mkdir(parents=True)
    _old(session_dir)

    manager = _FakeManager()
    reaper = _reaper(tmp_path, manager)

    await reaper._reap_directories({"user": set()})

    assert not session_dir.exists()
    assert manager.purged == ["tmp_session-1"]


async def test_reap_directories_keeps_known_and_fresh(tmp_path):
    root = tmp_path / "workspaces" / "user" / "_default"
    known = root / "known"
    fresh = root / "fresh"
    known.mkdir(parents=True)
    fresh.mkdir(parents=True)
    _old(known)

    manager = _FakeManager()
    reaper = _reaper(tmp_path, manager)

    await reaper._reap_directories({"user": {"known"}})

    assert known.exists()
    assert fresh.exists()
    assert manager.purged == []


async def test_reap_directories_dry_run_keeps_everything(tmp_path):
    root = tmp_path / "workspaces" / "user" / "_default"
    session_dir = root / "session-1"
    session_dir.mkdir(parents=True)
    _old(session_dir)

    manager = _FakeManager()
    reaper = _reaper(tmp_path, manager, dry_run=True)

    await reaper._reap_directories({"user": set()})

    assert session_dir.exists()
    assert manager.purged == []


async def test_reap_sandboxes_kills_only_old_orphan_temps(
    tmp_path, monkeypatch
):
    now = datetime.now(timezone.utc)
    infos = [
        SimpleNamespace(
            id="old-orphan",
            metadata={METADATA_WORKSPACE_ID_KEY: "tmp_old"},
            created_at=now - timedelta(days=8),
        ),
        SimpleNamespace(
            id="fresh-orphan",
            metadata={METADATA_WORKSPACE_ID_KEY: "tmp_fresh"},
            created_at=now,
        ),
        SimpleNamespace(
            id="known",
            metadata={METADATA_WORKSPACE_ID_KEY: "tmp_known"},
            created_at=now - timedelta(days=8),
        ),
        SimpleNamespace(
            id="space",
            metadata={METADATA_WORKSPACE_ID_KEY: "space-1"},
            created_at=now - timedelta(days=8),
        ),
    ]
    killed = []

    class FakeSandboxManager:
        async def list_sandbox_infos(self, sandbox_filter):
            return SimpleNamespace(sandbox_infos=infos)

        async def kill_sandbox(self, sandbox_id):
            killed.append(sandbox_id)

        async def close(self):
            return None

    async def fake_create(connection_config=None):
        return FakeSandboxManager()

    monkeypatch.setattr("opensandbox.SandboxManager.create", fake_create)

    reaper = _reaper(tmp_path, _FakeManager())
    await reaper._reap_sandboxes({"user": {"known"}})

    assert killed == ["old-orphan"]


async def test_sweep_aborts_when_enumeration_incomplete(
    tmp_path, monkeypatch
):
    class BrokenSessionFactory:
        def __call__(self):
            raise RuntimeError("db down")

    reaper = SandboxReaper(
        workspace_manager=_FakeManager(),
        storage=None,
        session_factory=BrokenSessionFactory(),
        workspace_root=str(tmp_path),
    )
    called = []

    async def fail(*args, **kwargs):
        called.append(True)

    monkeypatch.setattr(reaper, "_reap_directories", fail)
    monkeypatch.setattr(reaper, "_reap_sandboxes", fail)

    await reaper.sweep_once()

    assert called == []
