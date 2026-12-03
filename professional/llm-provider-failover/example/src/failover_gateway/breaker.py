"""A three-state circuit breaker: closed -> open -> half-open -> closed.

closed     requests flow; consecutive failures are counted.
open       requests are refused without touching the provider until
           `reset_after` seconds have passed since the breaker opened.
half-open  exactly one probe request is let through. Success closes the
           breaker; failure re-opens it and restarts the cool-down.
"""

from dataclasses import dataclass, field
from enum import Enum

from failover_gateway.clock import Clock


class BreakerState(Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half-open"


@dataclass
class CircuitBreaker:
    clock: Clock
    failure_threshold: int
    reset_after: float
    _state: BreakerState = field(default=BreakerState.CLOSED, init=False)
    _consecutive_failures: int = field(default=0, init=False)
    _opened_at: float = field(default=0.0, init=False)
    _probe_in_flight: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        if self.failure_threshold < 1:
            raise ValueError("failure_threshold must be at least 1")
        if self.reset_after <= 0:
            raise ValueError("reset_after must be positive")

    @property
    def state(self) -> BreakerState:
        """The state as of now, including a lazy open -> half-open transition."""
        if (
            self._state is BreakerState.OPEN
            and self.clock.now() - self._opened_at >= self.reset_after
        ):
            self._state = BreakerState.HALF_OPEN
        return self._state

    def try_acquire(self) -> bool:
        """Ask permission to send one request. Must be paired with a record_* call."""
        match (self.state, self._probe_in_flight):
            case (BreakerState.CLOSED, _):
                return True
            case (BreakerState.HALF_OPEN, False):
                self._probe_in_flight = True
                return True
            case _:
                return False

    def record_success(self) -> None:
        self._state = BreakerState.CLOSED
        self._consecutive_failures = 0
        self._probe_in_flight = False

    def record_failure(self) -> None:
        self._probe_in_flight = False
        if self._state is BreakerState.HALF_OPEN:
            self._trip()
            return
        self._consecutive_failures += 1
        if self._consecutive_failures >= self.failure_threshold:
            self._trip()

    def release(self) -> None:
        """End a request that says nothing about provider health (e.g. the client left)."""
        self._probe_in_flight = False

    def _trip(self) -> None:
        self._state = BreakerState.OPEN
        self._opened_at = self.clock.now()
        self._consecutive_failures = 0
