"""Measure what the isolation costs on this machine.

    uv run python bench.py

1. Per-task overhead of a fresh interpreter per task (max_tasks_per_child=1)
   versus reusing workers, on trivial tasks where overhead is all there is.
2. Recovery latency: wall time from submitting a task that kills its worker
   to the batch finishing, versus the same batch without the crash.
"""

from __future__ import annotations

import statistics
import time

from healing_pool.clock import FakeClock
from healing_pool.health import HealthMonitor, HealthPolicy
from healing_pool.supervisor import PoolConfig, Supervisor
from healing_pool.tasks import dispatch

TASKS = 40
WORKERS = 4
REPEATS = 3


def timed_run(items: list[dict[str, object]], **config: object) -> float:
    health = HealthMonitor(HealthPolicy(), FakeClock())
    with Supervisor(PoolConfig(max_workers=WORKERS, **config), health) as sup:
        sup.run(dispatch, [{"do": "measure", "id": "warm-up", "size": 1}] * WORKERS)
        start = time.perf_counter()
        sup.run(dispatch, items)
        return time.perf_counter() - start


def median_run(items: list[dict[str, object]], **config: object) -> float:
    return statistics.median(timed_run(items, **config) for _ in range(REPEATS))


def main() -> None:
    trivial = [
        {"do": "measure", "id": f"parcel-{n:03d}", "size": n} for n in range(TASKS)
    ]
    fresh = median_run(trivial)
    reused = median_run(trivial, max_tasks_per_child=None)
    per_task_ms = (fresh - reused) / TASKS * WORKERS * 1000
    print(f"{TASKS} trivial tasks on {WORKERS} workers (median of {REPEATS}):")
    print(f"  fresh process per task: {fresh:.2f}s")
    print(f"  reused workers:         {reused:.2f}s")
    print(f"  ~{per_task_ms:.0f} ms extra per task per worker slot")

    batch = [
        {"do": "measure", "id": f"parcel-{n:03d}", "size": n, "work_s": 0.2}
        for n in range(8)
    ]
    clean = median_run(batch)
    crashing = median_run([{"do": "crash_natively", "id": "parcel-999"}, *batch])
    print(
        f"\n8 x 200 ms tasks, with and without one native crash (median of {REPEATS}):"
    )
    print(f"  clean:            {clean:.2f}s")
    print(f"  with a crash:     {crashing:.2f}s (classify, rebuild, isolate, recover)")


if __name__ == "__main__":
    main()
