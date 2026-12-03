"""Pool health as a small state machine: HEALTHY -> DEGRADED -> QUARANTINED.

The state decides how much work the supervisor may run at once:

- HEALTHY: full concurrency.
- DEGRADED: reduced concurrency (by default one task at a time, "isolation
  mode"). Entered on any worker failure. Running alone gives a memory-hungry
  input the whole machine and makes the next failure attributable to exactly
  one input. Leaves after ``recover_after`` consecutive successes.
- QUARANTINED: nothing runs until a backoff expires. Entered when failures
  cluster (``quarantine_after`` within ``window_s``), which usually means the
  host is in trouble rather than one input. Backoff doubles on each
  consecutive quarantine, up to ``max_backoff_s``, and resets once healthy.
  When it expires the pool comes back DEGRADED, i.e. on probation.
"""

from __future__ import annotations

import enum
from collections import deque
from dataclasses import dataclass

from healing_pool.clock import Clock
from healing_pool.failures import FailureKind


class HealthState(enum.StrEnum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    QUARANTINED = "quarantined"


@dataclass(frozen=True)
class HealthPolicy:
    degraded_concurrency: int = 1
    recover_after: int = 3
    quarantine_after: int = 3
    window_s: float = 60.0
    base_backoff_s: float = 2.0
    max_backoff_s: float = 60.0

    def __post_init__(self) -> None:
        if self.degraded_concurrency < 1:
            raise ValueError("degraded_concurrency must be >= 1")
        if self.recover_after < 1 or self.quarantine_after < 1:
            raise ValueError("recover_after and quarantine_after must be >= 1")
        if not 0 < self.base_backoff_s <= self.max_backoff_s:
            raise ValueError("need 0 < base_backoff_s <= max_backoff_s")


@dataclass(frozen=True)
class Transition:
    at: float
    source: HealthState
    target: HealthState
    reason: str


class HealthMonitor:
    def __init__(self, policy: HealthPolicy, clock: Clock) -> None:
        self._policy = policy
        self._clock = clock
        self._state = HealthState.HEALTHY
        self._recent_failures: deque[float] = deque()
        self._successes_since_failure = 0
        self._consecutive_quarantines = 0
        self._quarantined_until = 0.0
        self.history: list[Transition] = []

    @property
    def state(self) -> HealthState:
        return self._state

    def concurrency(self, max_workers: int) -> int:
        match self._state:
            case HealthState.HEALTHY:
                return max_workers
            case HealthState.DEGRADED:
                return min(self._policy.degraded_concurrency, max_workers)
            case HealthState.QUARANTINED:
                return 0

    def backoff_remaining(self) -> float:
        if self._state is not HealthState.QUARANTINED:
            return 0.0
        return max(0.0, self._quarantined_until - self._clock.now())

    def wait_out_quarantine(self) -> None:
        """Block (via the clock) until quarantine ends, then go on probation."""
        if self._state is not HealthState.QUARANTINED:
            return
        self._clock.sleep(self.backoff_remaining())
        self._move(HealthState.DEGRADED, "backoff expired; probing")

    def record_success(self) -> None:
        self._successes_since_failure += 1
        degraded = self._state is HealthState.DEGRADED
        if degraded and self._successes_since_failure >= self._policy.recover_after:
            self._consecutive_quarantines = 0
            self._move(
                HealthState.HEALTHY, f"{self._successes_since_failure} clean tasks"
            )

    def record_failure(self, kind: FailureKind) -> None:
        if kind is FailureKind.TASK_ERROR:
            return  # the input was bad, the pool is fine
        now = self._clock.now()
        self._successes_since_failure = 0
        self._recent_failures.append(now)
        while (
            self._recent_failures
            and now - self._recent_failures[0] > self._policy.window_s
        ):
            self._recent_failures.popleft()

        if len(self._recent_failures) >= self._policy.quarantine_after:
            self._quarantine(kind)
        elif self._state is HealthState.HEALTHY:
            self._move(HealthState.DEGRADED, kind.value)

    def _quarantine(self, kind: FailureKind) -> None:
        backoff = min(
            self._policy.base_backoff_s * 2**self._consecutive_quarantines,
            self._policy.max_backoff_s,
        )
        self._consecutive_quarantines += 1
        self._quarantined_until = self._clock.now() + backoff
        self._recent_failures.clear()
        self._move(
            HealthState.QUARANTINED,
            f"{kind.value} x{self._policy.quarantine_after}; backoff {backoff:g}s",
        )

    def _move(self, target: HealthState, reason: str) -> None:
        if target is self._state:
            return
        self.history.append(Transition(self._clock.now(), self._state, target, reason))
        self._state = target
