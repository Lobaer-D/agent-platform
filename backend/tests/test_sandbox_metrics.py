from agent_platform.workspace.sandbox.metrics import SandboxMetrics


def test_snapshot_counts_and_durations():
    metrics = SandboxMetrics()

    metrics.inc("sandbox.initialize.success")
    metrics.inc("sandbox.initialize.success")
    metrics.inc("sandbox.initialize.failure")
    metrics.observe("sandbox.initialize", 0.1)
    metrics.observe("sandbox.initialize", 0.3)

    snapshot = metrics.snapshot()

    assert snapshot["counters"]["sandbox.initialize.success"] == 2
    assert snapshot["counters"]["sandbox.initialize.failure"] == 1
    duration = snapshot["durations_ms"]["sandbox.initialize"]
    assert duration["count"] == 2
    assert duration["avg"] == 200.0
    assert duration["max"] == 300.0
    assert duration["min"] == 100.0


def test_timer_records_once():
    metrics = SandboxMetrics()

    with metrics.timer("sandbox.prewarm"):
        pass

    assert metrics.snapshot()["durations_ms"]["sandbox.prewarm"]["count"] == 1
