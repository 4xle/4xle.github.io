"""End-to-end tests with real worker processes and real crashes."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from healing_pool import fakelib
from healing_pool.clock import FakeClock
from healing_pool.failures import FailureKind
from healing_pool.health import HealthMonitor, HealthPolicy, HealthState
from healing_pool.supervisor import PoolConfig, Supervisor
from healing_pool.tasks import dispatch


def make(
    max_workers: int = 2, **config: object
) -> tuple[Supervisor, HealthMonitor, FakeClock]:
    clock = FakeClock()
    health = HealthMonitor(HealthPolicy(recover_after=2), clock)
    return (
        Supervisor(PoolConfig(max_workers=max_workers, **config), health),
        health,
        clock,
    )


@pytest.fixture
def supervisor() -> Iterator[Supervisor]:
    sup, _, _ = make()
    with sup:
        yield sup


def measure(n: int) -> dict[str, object]:
    return {"do": "measure", "id": f"parcel-{n:03d}", "size": n}


def test_happy_path_preserves_order(supervisor: Supervisor) -> None:
    results = supervisor.run(dispatch, [measure(n) for n in range(5)])
    assert [r.value["cells"] for r in results] == [0, 1, 4, 9, 16]
    assert all(r.ok and r.runs == 1 for r in results)
    assert supervisor.rebuilds == 0


def test_native_crash_rebuilds_pool_and_spares_bystanders() -> None:
    sup, health, _ = make(max_workers=2)
    items = [
        measure(1),
        {"do": "crash_natively", "id": "parcel-002"},
        measure(3),
        measure(4),
    ]
    with sup:
        results = sup.run(dispatch, items)

    assert [r.ok for r in results] == [True, False, True, True]
    assert results[1].failure is FailureKind.CRASHED
    assert results[1].runs >= 2  # charged max_attempts times, plus any free requeue
    assert sup.rebuilds >= 2
    assert health.history[0].target is HealthState.DEGRADED


def test_oom_under_contention_succeeds_alone(tmp_path: Path) -> None:
    """War story 2: a huge input is OOM-killed next to neighbours, then fits alone."""
    sup, health, _ = make(max_workers=3)

    def item(n: int, size: int) -> dict[str, object]:
        return {
            "do": "measure_under_memory_budget",
            "id": f"parcel-{n:03d}",
            "size": size,
            "budget": 10,
            "ledger": str(tmp_path),
            "settle_s": 0.5,
            "work_s": 0.5,
        }

    with sup:
        results = sup.run(dispatch, [item(1, 2), item(2, 9), item(3, 2)])

    assert all(r.ok for r in results), [r.detail for r in results]
    assert results[1].value == {"id": "parcel-002", "cells": 81}
    assert results[1].runs == 2
    assert sup.rebuilds == 1
    assert "out_of_memory" in sup.events[0].message
    assert health.history[0].reason == "out_of_memory"


def test_soft_memory_error_is_retried_without_rebuilding(
    supervisor: Supervisor,
) -> None:
    items = [measure(1), {"do": "raise_memory_error", "id": "parcel-002"}]
    results = supervisor.run(dispatch, items)
    assert results[0].ok
    assert results[1].failure is FailureKind.OUT_OF_MEMORY
    assert results[1].runs == 2
    assert supervisor.rebuilds == 0


def test_ordinary_bug_is_reported_once_and_pool_stays_healthy() -> None:
    sup, health, _ = make()
    with sup:
        results = sup.run(
            dispatch, [{"do": "bad_input", "id": "parcel-001"}, measure(2)]
        )
    assert results[0].failure is FailureKind.TASK_ERROR
    assert results[0].runs == 1
    assert "malformed geometry" in results[0].detail
    assert health.state is HealthState.HEALTHY


def test_repeated_hard_kills_quarantine_with_backoff_and_still_finish() -> None:
    sup, health, clock = make(max_workers=2)
    items = [{"do": "killed_by_oom", "id": f"parcel-{n:03d}"} for n in range(3)] + [
        measure(9)
    ]
    with sup:
        results = sup.run(dispatch, items)

    assert [r.failure for r in results[:3]] == [FailureKind.OUT_OF_MEMORY] * 3
    assert results[3].ok
    assert HealthState.QUARANTINED in [t.target for t in health.history]
    assert clock.slept, "quarantine should have waited on the clock"


# --- War story 1: process-global library config leaking between tasks -------

LEAKY_BATCH = [
    {
        "do": "authenticate_then_read",
        "url": "store://provider-a/private.tif",
        "token": "fake-token",
    },
    {"do": "plain_read", "url": "store://provider-b/public-1.tif"},
    {"do": "plain_read", "url": "store://provider-b/public-2.tif"},
]


def test_control_a_reused_worker_leaks_the_auth_header() -> None:
    sup, _, _ = make(max_workers=1, max_tasks_per_child=None)
    with sup:
        results = sup.run(dispatch, LEAKY_BATCH)
    assert [r.value["status"] for r in results] == [200, 501, 501]


def test_one_task_per_process_stops_the_leak() -> None:
    sup, _, _ = make(max_workers=1)
    with sup:
        results = sup.run(dispatch, LEAKY_BATCH)
    assert [r.value["status"] for r in results] == [200, 200, 200]
    assert [r.value["sent_header"] for r in results] == [True, False, False]


def test_every_task_gets_a_fresh_process(supervisor: Supervisor) -> None:
    results = supervisor.run(dispatch, [{"do": "worker_pid"}] * 4)
    assert len({r.value for r in results}) == 4


def test_spawned_workers_do_not_inherit_parent_library_state() -> None:
    fakelib.set_config("HTTP_HEADER", "Authorization: Bearer set-in-parent")
    try:
        sup, _, _ = make(max_workers=1)
        with sup:
            [result] = sup.run(
                dispatch, [{"do": "plain_read", "url": "store://provider-b/x.tif"}]
            )
    finally:
        fakelib._CONFIG.clear()
    assert result.value["status"] == 200


def test_initialiser_scrubs_named_environment_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LIB_HTTP_HEADER_FILE", "/tmp/auth-headers")
    probe = {"do": "read_env", "name": "LIB_HTTP_HEADER_FILE"}

    leaky, _, _ = make(max_workers=1)
    with leaky:
        assert leaky.run(dispatch, [probe])[0].value == "/tmp/auth-headers"

    scrubbed, _, _ = make(max_workers=1, scrub_env=("LIB_HTTP_HEADER_FILE",))
    with scrubbed:
        assert scrubbed.run(dispatch, [probe])[0].value is None


def test_rejects_invalid_config() -> None:
    with pytest.raises(ValueError):
        PoolConfig(max_workers=0)
    with pytest.raises(ValueError):
        PoolConfig(max_workers=1, max_attempts=0)
