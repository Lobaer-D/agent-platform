from types import SimpleNamespace

from agent_platform.api.middleware import AuthMiddleware
from agent_platform.workspace.sandbox.workspace import PlatformOpenSandboxWorkspaceManager

WORKSPACE_ID = "a" * 32


class FakeStorage:
    async def get_session(self, user_id, agent_id, session_id):
        return SimpleNamespace(
            config=SimpleNamespace(workspace_id=WORKSPACE_ID)
        )


def _scope(manager, path_value=None):
    query = f"agent_id=agent-1&session_id=session-1"
    if path_value is not None:
        query += f"&path={path_value}"
    return {
        "type": "http",
        "query_string": query.encode("utf-8"),
        "app": SimpleNamespace(
            state=SimpleNamespace(
                storage=FakeStorage(),
                workspace_manager=manager,
            )
        ),
        "headers": [],
    }


def _middleware():
    return AuthMiddleware(
        app=lambda scope, receive, send: None,
        settings=None,
        session_factory=None,
    )


async def test_sandbox_guard_allows_mounted_paths(tmp_path):
    manager = PlatformOpenSandboxWorkspaceManager(
        workspace_root=str(tmp_path),
        domain="sandbox:8090",
    )
    middleware = _middleware()
    user = {"id": "user-1"}

    assert await middleware._workspace_path_allowed(
        _scope(manager, f"/workspace/user-1/{WORKSPACE_ID}/notes.txt"), user
    )
    assert await middleware._workspace_path_allowed(
        _scope(manager, "../sibling/notes.txt"), user
    )


async def test_sandbox_guard_rejects_escapes(tmp_path):
    manager = PlatformOpenSandboxWorkspaceManager(
        workspace_root=str(tmp_path),
        domain="sandbox:8090",
    )
    middleware = _middleware()
    user = {"id": "user-1"}

    for path_value in (
        "/etc/passwd",
        "../../../../etc/passwd",
        "/workspace-evil/notes.txt",
    ):
        assert not await middleware._workspace_path_allowed(
            _scope(manager, path_value), user
        )
