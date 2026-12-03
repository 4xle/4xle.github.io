import pytest
from healing_pool.clock import FakeClock
from healing_pool.failures import FailureKind
from healing_pool.health import HealthMonitor, HealthPolicy, HealthState

POLICY = HealthPolicy(
    degraded_concurrency=1,
    recover_after=2,
    quarantine_after=3,
    window_s=10.0,
    base_backoff_s=2.0,
    max_backoff_s=5.0,
)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def monitor(clock: FakeClock) -> HealthMonitor:
    return HealthMonitor(POLICY, clock)


def test_starts_healthy_at_full_width(monitor: HealthMonitor) -> None:
    assert monitor.state is HealthState.HEALTHY
    assert monitor.concurrency(4) == 4


def test_task_errors_do_not_affect_health(monitor: HealthMonitor) -> None:
    for _ in range(10):
        monitor.record_failure(FailureKind.TASK_ERROR)
    assert monitor.state is HealthState.HEALTHY


def test_one_crash_degrades_to_isolation_mode(monitor: HealthMonitor) -> None:
    monitor.record_failure(FailureKind.OUT_OF_MEMORY)
    assert monitor.state is HealthState.DEGRADED
    assert monitor.concurrency(4) == 1


def test_recovers_after_consecutive_successes(monitor: HealthMonitor) -> None:
    monitor.record_failure(FailureKind.CRASHED)
    monitor.record_success()
    assert monitor.state is HealthState.DEGRADED
    monitor.record_success()
    assert monitor.state is HealthState.HEALTHY


def test_failure_on_probation_resets_the_success_streak(monitor: HealthMonitor) -> None:
    monitor.record_failure(FailureKind.CRASHED)
    monitor.record_success()
    monitor.record_failure(FailureKind.CRASHED)
    monitor.record_success()
    assert monitor.state is HealthState.DEGRADED


def test_clustered_failures_quarantine_then_probe(
    monitor: HealthMonitor, clock: FakeClock
) -> None:
    for _ in range(3):
        monitor.record_failure(FailureKind.CRASHED)
    assert monitor.state is HealthState.QUARANTINED
    assert monitor.concurrency(4) == 0
    assert monitor.backoff_remaining() == 2.0

    monitor.wait_out_quarantine()

    assert clock.slept == [2.0]
    assert monitor.state is HealthState.DEGRADED
    assert [t.target for t in monitor.history] == [
        HealthState.DEGRADED,
        HealthState.QUARANTINED,
        HealthState.DEGRADED,
    ]


def test_failures_outside_the_window_do_not_count(
    monitor: HealthMonitor, clock: FakeClock
) -> None:
    monitor.record_failure(FailureKind.CRASHED)
    monitor.record_failure(FailureKind.CRASHED)
    clock.advance(11.0)
    monitor.record_failure(FailureKind.CRASHED)
    assert monitor.state is HealthState.DEGRADED


def test_backoff_doubles_caps_and_resets_once_healthy(
    monitor: HealthMonitor, clock: FakeClock
) -> None:
    def quarantine_and_wait() -> float:
        for _ in range(3):
            monitor.record_failure(FailureKind.OUT_OF_MEMORY)
        backoff = monitor.backoff_remaining()
        monitor.wait_out_quarantine()
        return backoff

    assert [quarantine_and_wait() for _ in range(3)] == [2.0, 4.0, 5.0]

    monitor.record_success()
    monitor.record_success()
    assert monitor.state is HealthState.HEALTHY
    assert quarantine_and_wait() == 2.0


def test_waiting_when_not_quarantined_is_a_no_op(
    monitor: HealthMonitor, clock: FakeClock
) -> None:
    monitor.wait_out_quarantine()
    assert clock.slept == []


@pytest.mark.parametrize(
    "kwargs",
    [
        {"degraded_concurrency": 0},
        {"recover_after": 0},
        {"base_backoff_s": 0.0},
        {"base_backoff_s": 10.0, "max_backoff_s": 5.0},
    ],
)
def test_rejects_nonsense_policies(kwargs: dict[str, float]) -> None:
    with pytest.raises(ValueError):
        HealthPolicy(**kwargs)
