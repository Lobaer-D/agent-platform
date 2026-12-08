import asyncio
import contextlib
import logging
from typing import Any, AsyncGenerator, Callable

from agentscope.middleware import MiddlewareBase

logger = logging.getLogger(__name__)


class SandboxKeepaliveMiddleware(MiddlewareBase):
    """Keep a session's sandbox from being swept during a long reply.

    The workspace manager evicts idle entries on a timer that only sees
    ``get_workspace`` calls. A reply that runs longer than the TTL would
    otherwise be paused mid-tool-call. This middleware refreshes the
    cache timestamp (and renews the server-side lifetime) while the
    reply is in flight.
    """

    def __init__(self, manager: Any, workspace: Any) -> None:
        self._manager = manager
        self._workspace = workspace
        self._workspace_id = getattr(workspace, "workspace_id", "")
        ttl = float(getattr(manager, "_ttl", 3600.0) or 3600.0)
        # Same cadence as WeKnora's keepalive (TTL / 3), with a floor
        # so a short TTL cannot turn into a hot loop.
        self._interval = max(60.0, ttl / 3.0)

    async def _heartbeat(self) -> None:
        while True:
            await asyncio.sleep(self._interval)
            touch = getattr(self._manager, "touch", None)
            if touch is not None and self._workspace_id:
                await touch(self._workspace_id)
            ensure_healthy = getattr(self._workspace, "ensure_healthy", None)
            if ensure_healthy is not None:
                try:
                    await ensure_healthy()
                except Exception:
                    logger.warning(
                        "Sandbox keepalive probe failed for %s",
                        self._workspace_id,
                        exc_info=True,
                    )

    async def on_reply(
        self,
        agent: Any,
        input_kwargs: dict,
        next_handler: Callable[..., AsyncGenerator],
    ) -> AsyncGenerator:
        task = asyncio.create_task(self._heartbeat())
        try:
            async for item in next_handler(**input_kwargs):
                yield item
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
