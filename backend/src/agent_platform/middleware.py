import asyncio
import json
import os
from typing import Any, Callable
from urllib.parse import parse_qs

from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from .audit import write_audit
from .auth import decode_access_token
from .models import User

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


def _match(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix + "/")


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
            user_root = os.path.realpath(manager.user_root_dir(user["id"]))
            workspace_root = os.path.realpath(
                manager.workspace_dir(user["id"], record.config.workspace_id)
            )
        except ValueError:
            return False
        candidate = os.path.realpath(
            path_value
            if os.path.isabs(path_value)
            else os.path.join(workspace_root, path_value)
        )
        try:
            return os.path.commonpath([user_root, candidate]) == user_root
        except ValueError:  # different drives on Windows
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

    def _action(self, method: str, path: str) -> str | None:
        if method == "POST" and path in ("/chat/", "/chat"):
            return "chat.submit"
        if method not in WRITE_METHODS:
            return None
        table = (
            "agent"
            if _match(path, "/agent")
            else "credential"
            if _match(path, "/credential")
            else "model"
            if _match(path, "/model")
            else None
        )
        if table is None:
            return None
        verb = {
            "POST": "create",
            "PUT": "update",
            "PATCH": "update",
            "DELETE": "delete",
        }[method]
        return f"{table}.{verb}"

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        method = scope.get("method", "GET")
        path = scope.get("path", "")
        action = self._action(method, path)
        if action is None:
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
                        action=action,
                        resource_type=(
                            action.split(".")[0] if "." in action else None
                        ),
                        ip=scope.get("client", (None, None))[0],
                    )
                )
            await send(message)

        return await self.app(scope, receive, send_wrapper)
