"""In-process counters for sandbox lifecycle observability.

The platform has no Prometheus endpoint today, so this keeps a small
process-local snapshot that the admin UI can read. Counters are updated
from the asyncio loop only, so plain dicts and ints are safe without a
lock. Restarting the process resets them; the persistent source of truth
for current state is ``platform_sandbox_assignments``.
"""

import time
from collections import defaultdict

from ...db.models import utcnow


class SandboxMetrics:
    """Counters plus simple duration aggregates."""

    def __init__(self) -> None:
        self.started_at = utcnow()
        self._counters: dict[str, int] = defaultdict(int)
        self._durations: dict[str, list[float]] = {}

    def inc(self, name: str, value: int = 1) -> None:
        self._counters[name] += value

    def observe(self, name: str, seconds: float) -> None:
        entry = self._durations.setdefault(name, [0.0, 0.0, 0.0, 0])
        entry[0] += seconds
        entry[1] = max(entry[1], seconds)
        entry[2] = seconds if entry[3] == 0 else min(entry[2], seconds)
        entry[3] += 1

    def timer(self, name: str) -> "_Timer":
        return _Timer(self, name)

    def snapshot(self) -> dict:
        return {
            "started_at": self.started_at.isoformat(),
            "counters": dict(sorted(self._counters.items())),
            "durations_ms": {
                name: {
                    "count": entry[3],
                    "avg": round(entry[0] / entry[3] * 1000, 1),
                    "max": round(entry[1] * 1000, 1),
                    "min": round(entry[2] * 1000, 1),
                }
                for name, entry in sorted(self._durations.items())
                if entry[3]
            },
        }


class _Timer:
    """Context manager recording one duration observation."""

    def __init__(self, metrics: SandboxMetrics, name: str) -> None:
        self._metrics = metrics
        self._name = name
        self._start = 0.0

    def __enter__(self) -> "_Timer":
        self._start = time.monotonic()
        return self

    def __exit__(self, *exc) -> bool:
        self._metrics.observe(
            self._name,
            time.monotonic() - self._start,
        )
        return False


#: Process-wide registry used by the workspace manager and admission.
sandbox_metrics = SandboxMetrics()
