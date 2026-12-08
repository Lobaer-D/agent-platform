"""Background task that removes expired conversation archives."""

from __future__ import annotations

import asyncio
import logging

from .archive import ArchiveStore

logger = logging.getLogger(__name__)


class ArchiveRetentionTask:
    def __init__(
        self,
        archive_store: ArchiveStore,
        *,
        interval_seconds: int,
        batch_size: int,
    ) -> None:
        self._store = archive_store
        self._interval = max(60, interval_seconds)
        self._batch_size = max(1, batch_size)

    async def run(self) -> None:
        while True:
            await self.purge_once()
            await asyncio.sleep(self._interval)

    async def purge_once(self) -> int:
        try:
            removed = await self._store.purge_expired(
                batch_size=self._batch_size
            )
        except Exception:
            logger.exception("conversation archive retention purge failed")
            return 0
        if removed:
            logger.info(
                "conversation archive retention removed %s sessions",
                removed,
            )
        return removed
