"""A supervisor that keeps a ProcessPoolExecutor useful when its workers die.

Three guarantees, in order of importance:

1. **No state leaks between tasks.** Workers are started with ``spawn`` (a
   fresh interpreter, nothing inherited from the parent's memory) and retired
   after ``max_tasks_per_child`` tasks (1 by default), so whatever a native
   library caches or configures globally dies with the task that set it.
2. **A dead worker does not kill the batch.** When the pool breaks, every
   in-flight future fails with ``BrokenProcessPool``. The supervisor works out
   why from the dead worker's exit code, rebuilds the pool and puts the
   in-flight inputs back on the queue.
3. **Repeated failures change behaviour.** Failures feed a
   :class:`~healing_pool.health.HealthMonitor`, which cuts concurrency (so a
   memory-hungry input gets the machine to itself and the culprit becomes
   identifiable) or pauses work entirely while failures are clustered.

An input is only *charged* an attempt when the failure can be pinned on it:
it raised, or it was the only victim, or the pool was already on probation.
Innocent bystanders of a crash are requeued for free.
"""

from __future__ import annotations

import multiprocessing
import os
import time
from collections import deque
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass
from types import TracebackType
from typing import Any

from healing_pool.failures import FailureKind, classify_exception, classify_exit_codes
from healing_pool.health import HealthMonitor, HealthState

_REAP_TIMEOUT_S = 2.0


@dataclass(frozen=True)
class PoolConfig:
    max_workers: int
    max_tasks_per_child: int | None = 1
    max_attempts: int = 2
    start_method: str = "spawn"
    scrub_env: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.max_workers < 1:
            raise ValueError("max_workers must be >= 1")
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")


@dataclass(frozen=True)
class TaskResult:
    index: int
    value: Any = None
    failure: FailureKind | None = None
    runs: int = 1
    detail: str = ""

    @property
    def ok(self) -> bool:
        return self.failure is None


@dataclass
class _Job:
    index: int
    item: Any
    charged: int = 0  # failures pinned on this input
    runs: int = 0  # times it was submitted, including free requeues


@dataclass(frozen=True)
class Event:
    kind: str
    message: str
    health: HealthState


def _scrub_environment(names: Sequence[str]) -> None:
    """Worker initialiser: drop env vars a parent may have set for other work."""
    for name in names:
        os.environ.pop(name, None)


class Supervisor:
    def __init__(self, config: PoolConfig, health: HealthMonitor) -> None:
        self._config = config
        self._health = health
        self._pool = self._build_pool()
        self.rebuilds = 0
        self.events: list[Event] = []

    def __enter__(self) -> Supervisor:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        self._pool.shutdown(wait=True, cancel_futures=True)

    def run(self, fn: Callable[[Any], Any], items: Iterable[Any]) -> list[TaskResult]:
        """Run ``fn`` over ``items``; always returns one result per input, in order."""
        queue = deque(_Job(index, item) for index, item in enumerate(items))
        total = len(queue)
        results: dict[int, TaskResult] = {}
        in_flight: dict[Future[Any], _Job] = {}

        while queue or in_flight:
            self._health.wait_out_quarantine()
            width = self._health.concurrency(self._config.max_workers)
            while queue and len(in_flight) < width:
                job = queue.popleft()
                job.runs += 1
                in_flight[self._pool.submit(fn, job.item)] = job

            done, _ = wait(in_flight, return_when=FIRST_COMPLETED)
            match any(_broke_pool(future) for future in done):
                case True:
                    wait(in_flight)  # once the pool breaks, every in-flight future fails
                    self._recover(in_flight, queue, results)
                    in_flight.clear()
                    continue
                case _:
                    for future in done:
                        self._settle(future, in_flight.pop(future), queue, results)

        return [results[index] for index in range(total)]

    def _settle(
        self,
        future: Future[Any],
        job: _Job,
        queue: deque[_Job],
        results: dict[int, TaskResult],
    ) -> None:
        """Handle a future whose worker survived: success, or an exception it raised."""
        exc = future.exception()
        if exc is None:
            results[job.index] = TaskResult(
                job.index, value=future.result(), runs=job.runs
            )
            self._health.record_success()
            return

        kind = classify_exception(exc)
        job.charged += 1
        self._health.record_failure(kind)
        self._log(kind.value, f"input {job.index} raised {type(exc).__name__}")
        if (
            kind is not FailureKind.TASK_ERROR
            and job.charged < self._config.max_attempts
        ):
            queue.appendleft(job)
            return
        results[job.index] = TaskResult(
            job.index, failure=kind, runs=job.runs, detail=str(exc)
        )

    def _recover(
        self,
        in_flight: dict[Future[Any], _Job],
        queue: deque[_Job],
        results: dict[int, TaskResult],
    ) -> None:
        """The pool is broken: classify, attribute, requeue and rebuild."""
        victims = [job for future, job in in_flight.items() if _broke_pool(future)]
        for future, job in in_flight.items():
            if not _broke_pool(future):  # finished before the break; keep its result
                self._settle(future, job, queue, results)

        kind = classify_exit_codes(self._worker_exit_codes())
        attributable = (
            len(victims) == 1 or self._health.state is not HealthState.HEALTHY
        )
        self._health.record_failure(kind)

        for job in sorted(victims, key=lambda j: j.index, reverse=True):
            job.charged += attributable
            if job.charged >= self._config.max_attempts:
                detail = f"worker died ({kind.value}) on every attempt"
                results[job.index] = TaskResult(
                    job.index, failure=kind, runs=job.runs, detail=detail
                )
                self._log("gave_up", f"input {job.index}: {detail}")
            else:
                queue.appendleft(job)

        self._pool.shutdown(wait=False, cancel_futures=True)
        self._pool = self._build_pool()
        self.rebuilds += 1
        suspects = ", ".join(str(job.index) for job in victims)
        self._log(
            "rebuilt", f"pool broke ({kind.value}) while running inputs [{suspects}]"
        )

    def _worker_exit_codes(self) -> list[int | None]:
        """Exit codes of the broken pool's workers.

        The stdlib does not say which worker died or how; this is the one place
        that reads a private attribute. If a future CPython removes it,
        classification degrades to CRASHED rather than failing.
        """
        processes = list((getattr(self._pool, "_processes", None) or {}).values())
        # Futures are failed *before* the executor's own thread reaps its
        # workers, so for a moment the dead worker's exit code reads as None.
        deadline = time.monotonic() + _REAP_TIMEOUT_S
        while (
            any(p.exitcode is None for p in processes) and time.monotonic() < deadline
        ):
            time.sleep(0.01)
        return [process.exitcode for process in processes]

    def _build_pool(self) -> ProcessPoolExecutor:
        return ProcessPoolExecutor(
            max_workers=self._config.max_workers,
            mp_context=multiprocessing.get_context(self._config.start_method),
            max_tasks_per_child=self._config.max_tasks_per_child,
            initializer=_scrub_environment,
            initargs=(self._config.scrub_env,),
        )

    def _log(self, kind: str, message: str) -> None:
        self.events.append(Event(kind, message, self._health.state))


def _broke_pool(future: Future[Any]) -> bool:
    return isinstance(future.exception(), BrokenProcessPool)
