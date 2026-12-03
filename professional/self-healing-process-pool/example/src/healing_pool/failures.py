"""Turn "something went wrong in a worker" into a decision the supervisor can act on.

The distinction that matters is *whose fault it was*:

- TASK_ERROR: the task raised an ordinary Python exception. The pool is fine and
  retrying the same input will fail the same way, so it is reported, not retried.
- OUT_OF_MEMORY: the task ran out of memory, either softly (``MemoryError``
  raised inside the worker) or hard (the kernel's OOM killer sent SIGKILL).
  Retrying with less running alongside it might succeed.
- CRASHED: the worker died some other way (segfault, abort, ``os._exit``) inside
  native code. The pool is broken and must be rebuilt.
"""

from __future__ import annotations

import enum
import signal
from collections.abc import Iterable


class FailureKind(enum.StrEnum):
    TASK_ERROR = "task_error"
    OUT_OF_MEMORY = "out_of_memory"
    CRASHED = "crashed"


def classify_exception(exc: BaseException) -> FailureKind:
    """Classify an exception that came back from a worker *without* breaking the pool."""
    if isinstance(exc, MemoryError):
        return FailureKind.OUT_OF_MEMORY
    return FailureKind.TASK_ERROR


def classify_exit_codes(exit_codes: Iterable[int | None]) -> FailureKind:
    """Classify a broken pool from the exit codes of the workers it was running.

    ``multiprocessing`` reports death-by-signal as a negative exit code. SIGKILL
    is what the Linux OOM killer sends, so it is read as memory exhaustion; any
    other abnormal exit is a native crash. Workers that are still running
    (``None``), exited cleanly (0) or were terminated by the executor while it
    tore the broken pool down (-SIGTERM) are bystanders, not the cause.
    """
    culprits = [code for code in exit_codes if code not in (None, 0, -signal.SIGTERM)]
    match -signal.SIGKILL in culprits:
        case True:
            return FailureKind.OUT_OF_MEMORY
        case _:
            return FailureKind.CRASHED
