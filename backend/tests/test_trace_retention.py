from unittest.mock import AsyncMock

from agent_platform.trace.retention import ArchiveRetentionTask


async def test_purge_once_delegates_to_store():
    store = AsyncMock()
    store.purge_expired.return_value = 3
    task = ArchiveRetentionTask(
        store,
        interval_seconds=86400,
        batch_size=50,
    )

    assert await task.purge_once() == 3
    store.purge_expired.assert_awaited_once_with(batch_size=50)


async def test_purge_once_swallows_store_errors():
    store = AsyncMock()
    store.purge_expired.side_effect = RuntimeError("db down")
    task = ArchiveRetentionTask(
        store,
        interval_seconds=86400,
        batch_size=50,
    )

    assert await task.purge_once() == 0
