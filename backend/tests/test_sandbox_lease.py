import asyncio

from agent_platform.workspace.sandbox.lease import SandboxLease


class _FakeRedis:
    def __init__(self, fail=False):
        self.store = {}
        self.fail = fail
        self.closed = False

    async def set(self, key, value, nx=False, px=None):
        if self.fail:
            raise RuntimeError("redis down")
        if nx and key in self.store:
            return None
        self.store[key] = value
        return True

    async def eval(self, script, numkeys, key, token, *args):
        if "del" in script:
            if self.store.get(key) == token:
                del self.store[key]
                return 1
            return 0
        if "pexpire" in script:
            return 1 if self.store.get(key) == token else 0
        return 0

    async def aclose(self):
        self.closed = True


async def test_acquire_and_release_roundtrip():
    client = _FakeRedis()
    lease = SandboxLease("redis://example", client=client)

    token = await lease.acquire("ws-1")

    assert token is not None
    key = "agent-platform:sandbox-lease:ws-1"
    assert client.store[key] == token

    await lease.release("ws-1", token)
    assert key not in client.store
    await lease.aclose()
    assert client.closed


async def test_second_waiter_acquires_after_release():
    client = _FakeRedis()
    first = SandboxLease("redis://example", client=client, wait_seconds=2)
    second = SandboxLease("redis://example", client=client, wait_seconds=2)
    token = await first.acquire("ws-1")

    waiter = asyncio.create_task(second.acquire("ws-1"))
    await asyncio.sleep(0)
    assert not waiter.done()

    await first.release("ws-1", token)
    second_token = await asyncio.wait_for(waiter, timeout=1.0)

    assert second_token is not None
    await second.release("ws-1", second_token)


async def test_wait_timeout_proceeds_without_lease():
    client = _FakeRedis()
    holder = SandboxLease("redis://example", client=client)
    token = await holder.acquire("ws-1")
    waiter = SandboxLease(
        "redis://example",
        client=client,
        wait_seconds=0.01,
    )

    assert await waiter.acquire("ws-1") is None

    await holder.release("ws-1", token)


async def test_redis_failure_falls_back_to_lock_free():
    lease = SandboxLease(
        "redis://example",
        client=_FakeRedis(fail=True),
    )

    assert await lease.acquire("ws-1") is None


async def test_no_redis_url_is_a_noop():
    lease = SandboxLease("")

    assert await lease.acquire("ws-1") is None
    await lease.release("ws-1", "token")
