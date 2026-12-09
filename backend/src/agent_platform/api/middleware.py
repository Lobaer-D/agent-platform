import asyncio
import json
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import parse_qs

from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..db.models import User
from ..security.audit import write_audit
from ..security.auth import decode_access_token
from ..trace.storage import delete_actor

PUBLIC_PATHS = (
    "/health",
    "/api/auth/login",
    "/docs",
    "/redoc",
    "/openapi.json",
)
API_PREFIXES = (
    "/api",
    "/agent",
    "/sessions",
    "/chat",
    "/background-tasks",
    "/channels",
    "/credential",
    "/model",
    "/embedding-model",
    "/tts-model",
    "/asr-model",
    "/asr",
    "/realtime",
    "/mcp",
    "/skill",
    "/workspace",
    "/hub",
    "/knowledge_bases",
    "/voice-profile",
    "/schedule",
    "/sop",
)
SPA_NAVIGATION_PREFIXES = ("/chat",)
ADMIN_WRITE_PREFIXES = (
    "/agent",
    "/credential",
    "/model",
    "/embedding-model",
    "/tts-model",
    "/asr-model",
    "/mcp",
    "/skill",
    "/hub",
    "/voice-profile",
    "/knowledge_bases",
    "/workspace/mcp",
    "/workspace/skill",
)
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@dataclass
class _AuditIntent:
    action: str
    resource_type: str | None = None
    resource_id: str | None = None
    session_id: str | None = None
    detail: dict[str, Any] | None = None


def _match(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix + "/")


def _query_params(scope: dict) -> dict[str, str]:
    parsed = parse_qs(
        scope.get("query_string", b"").decode("latin-1"),
        keep_blank_values=True,
    )
    return {key: values[0] for key, values in parsed.items()}


def _is_public(path: str, method: str) -> bool:
    if path in PUBLIC_PATHS:
        return True
    # SPA static assets and client-side routes: non-API GET/HEAD is public.
    return method in ("GET", "HEAD") and not any(
        _match(path, prefix) for prefix in API_PREFIXES
    )


def _accepts_html(scope: dict) -> bool:
    headers = dict(scope.get("headers") or [])
    accept = headers.get(b"accept", b"").decode("latin-1").lower()
    return "text/html" in accept


def _is_spa_navigation(scope: dict, path: str, method: str) -> bool:
    """Deep links into the user SPA share prefixes with AgentScope APIs.

    A browser navigation cannot carry the Authorization header, so serving
    the SPA shell must not require one. API clients send JSON/protobuf
    Accept headers and still go through token auth.
    """
    return (
        method in ("GET", "HEAD")
        and any(_match(path, prefix) for prefix in SPA_NAVIGATION_PREFIXES)
        and _accepts_html(scope)
    )


#: Fields a non-admin may change on their own session. Everything else
#: comes from the admin preset and must not be edited by users.
USER_SESSION_PATCH_FIELDS = {"name"}

#: AgentScope file-browsing endpoints accept paths outside the workspace
#: root. Users may browse their own workspaces but nothing outside their
#: user-level directory, so escaping ``path`` values are rejected here.
WORKSPACE_FILE_ENDPOINTS = {
    "/workspace/directories",
    "/workspace/files",
    "/workspace/files/text",
    "/workspace/files/download-token",
}


async def _buffer_json_body(
    receive: Callable,
) -> tuple[object, Callable]:
    """Buffer the request body for inspection, keeping it replayable.

    Returns the decoded JSON value (``{}`` when the body is not valid
    JSON) and an async callable that replays the original ASGI messages
    so the downstream app still sees the full body.
    """
    messages = []
    while True:
        message = await receive()
        messages.append(message)
        if message["type"] != "http.request" or not message.get(
            "more_body", False
        ):
            break
    raw = b"".join(
        message.get("body", b"")
        for message in messages
        if message["type"] == "http.request"
    )
    try:
        body: object = json.loads(raw or b"{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        body = {}
    index = 0

    async def replay():
        nonlocal index
        if index < len(messages):
            message = messages[index]
            index += 1
            return message
        return {"type": "http.request", "body": b"", "more_body": False}

    return body, replay


async def _read_session_patch(receive):
    """Buffer the request body so an allowed patch can still be read."""
    body, replay = await _buffer_json_body(receive)
    allowed = isinstance(body, dict) and set(body) <= USER_SESSION_PATCH_FIELDS
    return allowed, replay


def _is_download_token_request(scope: dict, method: str, path: str) -> bool:
    """Browser navigations authenticate with a download token, not a JWT.

    ``GET /workspace/files`` accepts ``token`` in the query string so the
    browser can save the response directly. The token is signed by the
    workspace service and verified by the route; it is not a bearer JWT.
    """
    if method != "GET" or path != "/workspace/files":
        return False
    headers = {key.lower() for key, _ in scope.get("headers") or []}
    if b"authorization" in headers:
        return False
    query = parse_qs(
        scope.get("query_string", b"").decode("latin-1"),
        keep_blank_values=True,
    )
    return bool((query.get("token") or [""])[0])


def _extract_token(scope: dict) -> str | None:
    headers = dict(scope.get("headers") or [])
    raw = headers.get(b"authorization")
    if raw:
        value = raw.decode("latin-1")
        if value.lower().startswith("bearer "):
            return value[7:].strip()
    query = scope.get("query_string", b"").decode("latin-1")
    for part in query.split("&"):
        if part.startswith("token="):
            return part[6:]
    return None


class AuthMiddleware:
    def __init__(
        self,
        app: Any,
        settings: Any,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self.app = app
        self.settings = settings
        self.session_factory = session_factory
        self._cache: dict[str, tuple[float, dict | None]] = {}

    async def _load_user(self, user_id: str) -> dict | None:
        now = asyncio.get_running_loop().time()
        cached = self._cache.get(user_id)
        if cached and cached[0] > now:
            return cached[1]
        async with self.session_factory() as session:
            user = await session.scalar(select(User).where(User.id == user_id))
        value = (
            None
            if user is None
            else {
                "id": user.id,
                "username": user.username,
                "display_name": user.display_name,
                "role": user.role,
                "status": user.status,
            }
        )
        self._cache[user_id] = (now + 60.0, value)
        return value

    async def _workspace_path_allowed(self, scope, user: dict) -> bool:
        """Whether a file request's ``path`` stays inside its workspace."""
        query = parse_qs(
            scope.get("query_string", b"").decode("latin-1"),
            keep_blank_values=True,
        )
        path_value = (query.get("path") or [""])[0]
        if not path_value:
            return True
        agent_id = (query.get("agent_id") or [""])[0]
        session_id = (query.get("session_id") or [""])[0]
        if not agent_id or not session_id:
            return False

        app = scope.get("app")
        state = getattr(app, "state", None)
        storage = getattr(state, "storage", None)
        manager = getattr(state, "workspace_manager", None)
        if storage is None or manager is None:
            # Cannot resolve the root; let the upstream route answer.
            return True
        record = await storage.get_session(user["id"], agent_id, session_id)
        if record is None or not record.config.workspace_id:
            # Missing sessions and unbound workspaces are upstream concerns.
            return True
        try:
            return manager.is_file_path_allowed(
                user["id"],
                record.config.workspace_id,
                path_value,
            )
        except Exception:
            return False

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)

        method = scope.get("method", "GET")
        path = scope.get("path", "")
        if scope["type"] == "http" and (
            method == "OPTIONS"
            or _is_public(path, method)
            or _is_spa_navigation(scope, path, method)
            or _is_download_token_request(scope, method, path)
        ):
            if path == "/health":
                # AgentScope's health route declares get_current_user_id as
                # a dependency; keep it public but satisfy the dependency.
                scope["headers"] = [
                    (key, value)
                    for key, value in scope.get("headers", [])
                    if key.lower() != b"x-user-id"
                ] + [(b"x-user-id", b"health")]
            return await self.app(scope, receive, send)

        token = _extract_token(scope)
        payload = decode_access_token(token, self.settings) if token else None
        if payload is None:
            return await self._deny(scope, receive, send, 401, "Not authenticated.")

        user = await self._load_user(str(payload.get("sub", "")))
        if user is None or user["status"] != "active":
            return await self._deny(scope, receive, send, 401, "Not authenticated.")

        if (
            method in WRITE_METHODS
            and any(_match(path, prefix) for prefix in ADMIN_WRITE_PREFIXES)
            and user["role"] != "admin"
        ):
            return await self._deny(scope, receive, send, 403, "Admin only.")

        if (
            method == "PATCH"
            and _match(path, "/sessions")
            and user["role"] != "admin"
        ):
            allowed, receive = await _read_session_patch(receive)
            if not allowed:
                return await self._deny(
                    scope,
                    receive,
                    send,
                    403,
                    "用户不能修改智能体配置。",
                )

        if (
            method == "POST"
            and _match(path, "/sessions")
            and user["role"] != "admin"
        ):
            # AgentScope's raw session-create route lets the client choose
            # ``workspace_id``, which becomes a filesystem path. Non-admins
            # must go through the platform's own session endpoint instead.
            body, receive = await _buffer_json_body(receive)
            if (
                isinstance(body, dict)
                and "workspace_id" in body
                and body["workspace_id"] not in (None, "")
            ):
                return await self._deny(
                    scope,
                    receive,
                    send,
                    403,
                    "用户不能指定工作空间。",
                )

        if path in WORKSPACE_FILE_ENDPOINTS and not await self._workspace_path_allowed(
            scope, user
        ):
            return await self._deny(
                scope,
                receive,
                send,
                403,
                "不能访问工作区外的文件。",
            )

        scope.setdefault("state", {})["user"] = user
        headers = [
            (key, value)
            for key, value in scope.get("headers", [])
            if key.lower() != b"x-user-id"
        ]
        headers.append((b"x-user-id", user["id"].encode("utf-8")))
        scope["headers"] = headers
        with delete_actor(user["id"], user["username"]):
            return await self.app(scope, receive, send)

    async def _deny(self, scope, receive, send, status_code: int, detail: str):
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 4401})
            return
        response = JSONResponse(
            status_code=status_code,
            content={"detail": detail},
        )
        await response(scope, receive, send)


class AuditMiddleware:
    def __init__(
        self,
        app: Any,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self.app = app
        self.session_factory = session_factory

    async def _intent(self, scope, method, path, receive):
        if method == "POST" and path in ("/chat/", "/chat"):
            body, replay = await _buffer_json_body(receive)
            body = body if isinstance(body, dict) else {}
            return (
                _AuditIntent(
                    action="chat.submit",
                    resource_type="session",
                    session_id=str(body.get("session_id") or "") or None,
                    detail={"agent_id": body.get("agent_id")},
                ),
                replay,
            )
        if method == "POST" and path in ("/sessions/", "/sessions"):
            body, replay = await _buffer_json_body(receive)
            body = body if isinstance(body, dict) else {}
            return (
                _AuditIntent(
                    action="session.create",
                    resource_type="session",
                    detail={
                        "agent_id": body.get("agent_id"),
                        "workspace_id": body.get("workspace_id"),
                    },
                ),
                replay,
            )
        if method == "DELETE" and path.startswith("/sessions/"):
            rest = path[len("/sessions/") :]
            if rest and "/" not in rest:
                return (
                    _AuditIntent(
                        action="session.delete",
                        resource_type="session",
                        session_id=rest,
                        detail={
                            "agent_id": _query_params(scope).get("agent_id")
                        },
                    ),
                    receive,
                )
        params = _query_params(scope)
        if method == "PUT" and path == "/workspace/files/text":
            target = params.get("path") or None
            return (
                _AuditIntent(
                    action="file.write",
                    resource_type="workspace_file",
                    resource_id=target,
                    session_id=params.get("session_id") or None,
                    detail={"agent_id": params.get("agent_id"), "path": target},
                ),
                receive,
            )
        if method == "POST" and path in (
            "/workspace/skill/upload",
            "/workspace/skill/from-library",
        ):
            return (
                _AuditIntent(
                    action="skill.upload",
                    resource_type="skill",
                    session_id=params.get("session_id") or None,
                    detail={"agent_id": params.get("agent_id")},
                ),
                receive,
            )
        if (
            method == "DELETE"
            and _match(path, "/workspace/skill")
            and path not in ("/workspace/skill", "/workspace/skill/")
        ):
            return (
                _AuditIntent(
                    action="skill.delete",
                    resource_type="skill",
                    resource_id=path.rsplit("/", 1)[-1] or None,
                    session_id=params.get("session_id") or None,
                    detail={"agent_id": params.get("agent_id")},
                ),
                receive,
            )
        if method == "POST" and path in (
            "/workspace/mcp",
            "/workspace/mcp/from-library",
        ):
            return (
                _AuditIntent(
                    action="mcp.add",
                    resource_type="mcp",
                    session_id=params.get("session_id") or None,
                    detail={"agent_id": params.get("agent_id")},
                ),
                receive,
            )
        if (
            method == "DELETE"
            and _match(path, "/workspace/mcp")
            and path not in ("/workspace/mcp", "/workspace/mcp/")
        ):
            return (
                _AuditIntent(
                    action="mcp.remove",
                    resource_type="mcp",
                    resource_id=path.rsplit("/", 1)[-1] or None,
                    session_id=params.get("session_id") or None,
                    detail={"agent_id": params.get("agent_id")},
                ),
                receive,
            )
        # Keep the existing agent/credential/model admin-write auditing.
        if method in WRITE_METHODS:
            for table in ("agent", "credential", "model"):
                if _match(path, f"/{table}"):
                    verb = {
                        "POST": "create",
                        "PUT": "update",
                        "PATCH": "update",
                        "DELETE": "delete",
                    }[method]
                    return (
                        _AuditIntent(
                            action=f"{table}.{verb}",
                            resource_type=table,
                        ),
                        receive,
                    )
        return None, receive

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        method = scope.get("method", "GET")
        path = scope.get("path", "")
        intent, receive = await self._intent(scope, method, path, receive)
        if intent is None:
            return await self.app(scope, receive, send)

        user = (scope.get("state") or {}).get("user") or {}

        async def send_wrapper(message):
            if (
                message["type"] == "http.response.start"
                and 200 <= message["status"] < 300
            ):
                asyncio.create_task(
                    write_audit(
                        self.session_factory,
                        user_id=user.get("id"),
                        username=user.get("username", ""),
                        action=intent.action,
                        resource_type=intent.resource_type,
                        resource_id=intent.resource_id,
                        session_id=intent.session_id,
                        detail=intent.detail,
                        ip=scope.get("client", (None, None))[0],
                    )
                )
            await send(message)

        return await self.app(scope, receive, send_wrapper)
