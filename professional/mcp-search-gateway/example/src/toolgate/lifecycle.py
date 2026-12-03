"""Graceful-shutdown handshake for a long-lived, shared gateway.

The gateway is shared by several clients, so stopping it is a request, not a
signal:

* the caller must pass an explicit confirmation phrase (an agent that merely
  *mentions* shutting down must not trigger it);
* the reply is always produced before the process stops, because the shutdown
  request is itself an in-flight call and the gateway only stops when the
  in-flight count reaches zero;
* once draining, new calls are refused with a clear message instead of hanging;
* the ``on_stopped`` hook runs exactly once (release the PID file, close
  backends).
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from enum import Enum

CONFIRMATION_PHRASE = "stop the gateway now"


class Phase(Enum):
    SERVING = "serving"
    DRAINING = "draining"
    STOPPED = "stopped"


class GatewayClosing(Exception):
    """Raised when a call arrives after shutdown has been requested."""


@dataclass(frozen=True)
class ShutdownReply:
    accepted: bool
    message: str


class Lifecycle:
    def __init__(self, on_stopped: Callable[[], None]) -> None:
        self._on_stopped = on_stopped
        self._phase = Phase.SERVING
        self._in_flight = 0
        self._cond = threading.Condition()

    @property
    def phase(self) -> Phase:
        return self._phase

    @property
    def in_flight(self) -> int:
        return self._in_flight

    @contextmanager
    def call(self) -> Iterator[None]:
        with self._cond:
            if self._phase is not Phase.SERVING:
                raise GatewayClosing(
                    f"gateway is {self._phase.value}; not accepting new calls"
                )
            self._in_flight += 1
        try:
            yield
        finally:
            self._finish_call()

    def _finish_call(self) -> None:
        with self._cond:
            self._in_flight -= 1
            stop_now = self._phase is Phase.DRAINING and self._in_flight == 0
            if stop_now:
                self._phase = Phase.STOPPED
            self._cond.notify_all()
        if stop_now:
            self._on_stopped()

    def request_shutdown(self, confirmation: str) -> ShutdownReply:
        """Begin draining. Call this from *inside* ``call()`` so the reply goes out first."""
        if confirmation != CONFIRMATION_PHRASE:
            return ShutdownReply(
                False, f"Not shutting down. Pass confirmation={CONFIRMATION_PHRASE!r}."
            )
        with self._cond:
            if self._phase is Phase.SERVING:
                self._phase = Phase.DRAINING
            others = max(self._in_flight - 1, 0)
            # Called from outside any call (e.g. a signal handler): nothing to drain.
            stop_now = self._phase is Phase.DRAINING and self._in_flight == 0
            if stop_now:
                self._phase = Phase.STOPPED
                self._cond.notify_all()
        if stop_now:
            self._on_stopped()
        return ShutdownReply(
            True, f"Shutdown accepted; draining {others} other in-flight call(s)."
        )

    def wait_stopped(self, timeout: float) -> bool:
        with self._cond:
            return self._cond.wait_for(
                lambda: self._phase is Phase.STOPPED, timeout=timeout
            )
