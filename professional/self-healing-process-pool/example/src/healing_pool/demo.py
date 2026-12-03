"""Run one mixed batch through the supervisor and print what happened.

uv run python -m healing_pool.demo
"""

from __future__ import annotations

import tempfile
from typing import Any

from healing_pool.clock import MonotonicClock
from healing_pool.health import HealthMonitor, HealthPolicy
from healing_pool.supervisor import PoolConfig, Supervisor
from healing_pool.tasks import dispatch


def build_batch(ledger: str) -> list[dict[str, Any]]:
    def sized(n: int, size: int) -> dict[str, Any]:
        return {
            "do": "measure_under_memory_budget",
            "id": f"parcel-{n:03d}",
            "size": size,
            "budget": 10,
            "ledger": ledger,
            "settle_s": 0.3,
            "work_s": 0.3,
        }

    return [
        sized(1, 2),
        sized(2, 9),  # fits alone, not alongside its neighbours
        sized(3, 2),
        {"do": "crash_natively", "id": "parcel-004"},
        {"do": "bad_input", "id": "parcel-005"},
        sized(6, 2),
    ]


def main() -> None:
    health = HealthMonitor(
        HealthPolicy(recover_after=2, base_backoff_s=0.5), MonotonicClock()
    )
    with (
        tempfile.TemporaryDirectory() as ledger,
        Supervisor(PoolConfig(max_workers=3), health) as sup,
    ):
        results = sup.run(dispatch, build_batch(ledger))

    for result in results:
        outcome = "ok" if result.ok else f"FAILED ({result.failure}) {result.detail}"
        print(f"input {result.index}: runs={result.runs} {outcome}")
    print(f"\npool rebuilds: {sup.rebuilds}")
    for transition in health.history:
        print(
            f"health: {transition.source} -> {transition.target} ({transition.reason})"
        )
    for event in sup.events:
        print(f"event [{event.health}]: {event.kind}: {event.message}")


if __name__ == "__main__":
    main()
