"""Admission control for sandbox creation.

Two limits matter in production: how many sandboxes may run at once
(per user and globally), and how many may be *created* concurrently.
The assignment table is the source of truth for running sandboxes; a
small in-process reservation set covers the window between admission
and the ``running`` state being persisted, so two concurrent turns in
the same process cannot both pass the last slot.

Cross-replica enforcement is best-effort: another replica may pass the
same check before either row becomes ``running``. Exact global quotas
need a shared lease (Redis), which is a separate P2 item.
"""

import asyncio
import logging

from .metrics import sandbox_metrics

logger = logging.getLogger(__name__)


class SandboxQuotaExceeded(RuntimeError):
    """Raised when a sandbox cannot be created within the configured quota."""


class SandboxAdmission:
    """Check quota and cap concurrent sandbox builds."""

    def __init__(
        self,
        *,
        store=None,
        max_per_user: int = 0,
        max_global: int = 0,
        max_concurrency: int = 4,
    ) -> None:
        self._store = store
        self._max_per_user = max(0, max_per_user)
        self._max_global = max(0, max_global)
        self._semaphore = asyncio.Semaphore(max(1, max_concurrency))
        self._lock = asyncio.Lock()
        # workspace_id -> user_id for builds that were admitted but have
        # not reached ``running`` yet (state write happens after this).
        self._admitted: dict[str, str] = {}

    def set_store(self, store) -> None:
        """Attach the assignment repository once the DB is ready."""
        self._store = store

    async def _count_active(self, user_id: str | None = None) -> int:
        if self._store is None:
            return 0
        try:
            return await self._store.count_active(user_id=user_id)
        except Exception:
            # A database hiccup must not block all sandbox creation.
            logger.warning(
                "Failed to count active sandboxes; skipping quota check",
                exc_info=True,
            )
            return 0

    async def acquire(self, *, user_id: str, workspace_id: str) -> None:
        """Reserve a build slot or raise :class:`SandboxQuotaExceeded`.

        The semaphore is held until :meth:`release`, so it bounds
        concurrent container creates across all users.
        """
        async with self._lock:
            if workspace_id in self._admitted:
                return
            if self._max_per_user:
                active = await self._count_active(user_id)
                active += sum(
                    1
                    for admitted_user in self._admitted.values()
                    if admitted_user == user_id
                )
                if active >= self._max_per_user:
                    sandbox_metrics.inc("sandbox.quota.denied")
                    raise SandboxQuotaExceeded(
                        f"沙箱数量已达上限（每用户 {self._max_per_user} 个），"
                        "请先关闭其他会话或稍后重试。"
                    )
            if self._max_global:
                active = await self._count_active()
                active += len(self._admitted)
                if active >= self._max_global:
                    sandbox_metrics.inc("sandbox.quota.denied")
                    raise SandboxQuotaExceeded(
                        f"沙箱数量已达上限（全局 {self._max_global} 个），"
                        "请稍后重试。"
                    )
            await self._semaphore.acquire()
            self._admitted[workspace_id] = user_id

    async def release(self, workspace_id: str) -> None:
        """Release the slot reserved for ``workspace_id``."""
        if self._admitted.pop(workspace_id, None) is not None:
            self._semaphore.release()
