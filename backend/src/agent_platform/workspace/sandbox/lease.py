"""Best-effort cross-replica lock around sandbox initialization.

Two replicas can serve the same ``workspace_id`` concurrently. The
upstream manager's lock is process-local, so both could create a
sandbox; the second then attaches to the first only on a later lookup,
leaving a duplicate behind. This lease serializes ``initialize()``
through Redis.

Semantics are deliberately best-effort: when Redis is unreachable or
the wait times out, creation proceeds without the lease. That keeps a
Redis outage from taking chat down, at the cost of falling back to the
previous (duplicate-creating) behaviour. TTL renewal covers long
bootstraps; a crashed replica releases its lease after one TTL.
"""

import asyncio
import logging
import time
import uuid

logger = logging.getLogger(__name__)

_RELEASE_SCRIPT = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('del', KEYS[1])
end
return 0
"""

_RENEW_SCRIPT = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('pexpire', KEYS[1], ARGV[2])
end
return 0
"""

_KEY_PREFIX = "agent-platform:sandbox-lease:"


class SandboxLease:
    """Redis ``SET NX PX`` lock keyed by workspace id."""

    def __init__(
        self,
        redis_url: str,
        *,
        ttl_seconds: int = 120,
        wait_seconds: float = 300.0,
        client=None,
    ) -> None:
        self._redis_url = redis_url
        self._ttl = max(10, ttl_seconds)
        self._wait = max(0.0, wait_seconds)
        self._client = client
        self._renewals: dict[tuple[str, str], asyncio.Task] = {}

    async def _get_client(self):
        if self._client is None:
            import redis.asyncio as aioredis

            self._client = aioredis.from_url(
                self._redis_url,
                decode_responses=True,
            )
        return self._client

    async def acquire(self, workspace_id: str) -> str | None:
        """Return a lease token, or ``None`` when proceeding lock-free."""
        if not self._redis_url and self._client is None:
            return None
        key = _KEY_PREFIX + workspace_id
        token = uuid.uuid4().hex
        deadline = time.monotonic() + self._wait
        try:
            client = await self._get_client()
            while True:
                acquired = await client.set(
                    key,
                    token,
                    nx=True,
                    px=self._ttl * 1000,
                )
                if acquired:
                    self._renewals[(key, token)] = asyncio.create_task(
                        self._renew(client, key, token)
                    )
                    return token
                if time.monotonic() >= deadline:
                    logger.warning(
                        "Sandbox lease for %s timed out; proceeding without",
                        workspace_id,
                    )
                    return None
                await asyncio.sleep(0.25)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning(
                "Sandbox lease unavailable for %s; proceeding without",
                workspace_id,
                exc_info=True,
            )
            return None

    async def _renew(self, client, key: str, token: str) -> None:
        try:
            while True:
                await asyncio.sleep(self._ttl / 3.0)
                renewed = await client.eval(
                    _RENEW_SCRIPT,
                    1,
                    key,
                    token,
                    self._ttl * 1000,
                )
                if not renewed:
                    return
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning(
                "Failed to renew sandbox lease %s",
                key,
                exc_info=True,
            )

    async def release(self, workspace_id: str, token: str) -> None:
        """Drop the lease if this replica still owns it."""
        if self._client is None and not self._redis_url:
            return
        key = _KEY_PREFIX + workspace_id
        task = self._renewals.pop((key, token), None)
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        try:
            client = await self._get_client()
            await client.eval(_RELEASE_SCRIPT, 1, key, token)
        except Exception:
            logger.warning(
                "Failed to release sandbox lease %s",
                key,
                exc_info=True,
            )

    async def aclose(self) -> None:
        """Cancel renewals and close the Redis client."""
        for task in list(self._renewals.values()):
            task.cancel()
        if self._renewals:
            await asyncio.gather(
                *self._renewals.values(),
                return_exceptions=True,
            )
            self._renewals.clear()
        if self._client is not None:
            close = getattr(self._client, "aclose", None)
            if close is None:
                close = getattr(self._client, "close", None)
            if close is not None:
                try:
                    await close()
                except Exception:
                    logger.warning(
                        "Failed to close sandbox lease client",
                        exc_info=True,
                    )
            self._client = None
