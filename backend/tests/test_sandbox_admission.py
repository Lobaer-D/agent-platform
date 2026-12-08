import asyncio

import pytest

from agent_platform.workspace.sandbox.admission import (
    SandboxAdmission,
    SandboxQuotaExceeded,
)


class _FakeStore:
    def __init__(self, *, per_user=None, total=0, fail=False):
        self.per_user = per_user or {}
        self.total = total
        self.fail = fail

    async def count_active(self, user_id=None):
        if self.fail:
            raise RuntimeError("db down")
        if user_id is None:
            return self.total
        return self.per_user.get(user_id, 0)


async def test_unlimited_admission_always_passes():
    admission = SandboxAdmission(store=_FakeStore())

    await admission.acquire(user_id="u1", workspace_id="w1")
    await admission.release("w1")


async def test_per_user_quota_rejects_at_limit():
    admission = SandboxAdmission(
        store=_FakeStore(per_user={"u1": 1}),
        max_per_user=1,
    )

    with pytest.raises(SandboxQuotaExceeded):
        await admission.acquire(user_id="u1", workspace_id="w1")

    # Another user is unaffected.
    await admission.acquire(user_id="u2", workspace_id="w2")
    await admission.release("w2")


async def test_global_quota_rejects_at_limit():
    admission = SandboxAdmission(
        store=_FakeStore(total=2),
        max_global=2,
    )

    with pytest.raises(SandboxQuotaExceeded):
        await admission.acquire(user_id="u1", workspace_id="w1")


async def test_in_process_reservations_count_toward_quota():
    admission = SandboxAdmission(
        store=_FakeStore(),
        max_per_user=1,
    )

    await admission.acquire(user_id="u1", workspace_id="w1")
    with pytest.raises(SandboxQuotaExceeded):
        await admission.acquire(user_id="u1", workspace_id="w2")

    await admission.release("w1")
    await admission.acquire(user_id="u1", workspace_id="w2")
    await admission.release("w2")


async def test_concurrency_cap_queues_creates():
    admission = SandboxAdmission(
        store=_FakeStore(),
        max_concurrency=1,
    )
    await admission.acquire(user_id="u1", workspace_id="w1")

    waiter = asyncio.create_task(
        admission.acquire(user_id="u2", workspace_id="w2")
    )
    await asyncio.sleep(0.01)
    assert not waiter.done()

    await admission.release("w1")
    await asyncio.wait_for(waiter, timeout=1.0)
    await admission.release("w2")


async def test_store_failure_does_not_block_creation():
    admission = SandboxAdmission(
        store=_FakeStore(fail=True),
        max_per_user=1,
    )

    await admission.acquire(user_id="u1", workspace_id="w1")
    await admission.release("w1")
