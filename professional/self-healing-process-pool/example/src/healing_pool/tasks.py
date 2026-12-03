"""Synthetic tasks, including ones that fail the way native libraries do.

Every function here is module-level so it pickles across a ``spawn`` boundary.
Inputs are plain dicts: ``{"id": "parcel-001", "size": 3, ...}``.
"""

from __future__ import annotations

import os
import signal
import time
from pathlib import Path
from typing import Any

from healing_pool import fakelib

Item = dict[str, Any]


def measure(item: Item) -> dict[str, Any]:
    """A well-behaved task: pretend to read and summarise a raster."""
    time.sleep(item.get("work_s", 0.0))
    return {"id": item["id"], "cells": item["size"] ** 2}


def crash_natively(item: Item) -> dict[str, Any]:
    """Die the way a segfault in C code does: no exception, no cleanup."""
    os._exit(139)


def raise_memory_error(item: Item) -> dict[str, Any]:
    """A 'soft' out-of-memory: the allocator fails and Python raises."""
    raise MemoryError(f"cannot allocate buffer for {item['id']}")


def killed_by_oom(item: Item) -> dict[str, Any]:
    """A 'hard' out-of-memory: what the kernel OOM killer does to the process."""
    os.kill(os.getpid(), signal.SIGKILL)
    raise AssertionError("unreachable")


def measure_under_memory_budget(item: Item) -> dict[str, Any]:
    """Like ``measure``, but a shared memory budget is enforced across workers.

    Each running task registers its size in ``item["ledger"]`` (a directory
    shared by all workers). If the sizes of everything running at once exceed
    ``item["budget"]``, the newcomer is OOM-killed, as the kernel would. A big
    input therefore fits when it has the machine to itself but not alongside
    neighbours: the supervisor is never told any of this.
    """
    ledger = Path(item["ledger"])
    entry = ledger / f"{os.getpid()}.size"
    entry.write_text(str(item["size"]), encoding="utf-8")
    try:
        time.sleep(item.get("settle_s", 0.05))
        sizes = [
            int(p.read_text(encoding="utf-8"))
            for p in ledger.glob("*.size")
            if _is_alive(int(p.stem))
        ]
        # Like the kernel, kill the biggest consumer once the budget is exceeded.
        if sum(sizes) > item["budget"] and item["size"] == max(sizes):
            entry.unlink()
            killed_by_oom(item)
        return measure(item)
    finally:
        entry.unlink(missing_ok=True)


def bad_input(item: Item) -> dict[str, Any]:
    """An ordinary bug: the pool is fine, the input is not."""
    raise ValueError(f"malformed geometry in {item['id']}")


def authenticate_then_read(item: Item) -> dict[str, Any]:
    """Task A: talks to provider-a, which needs a credential header.

    It sets the header *globally*, the way some native libraries only offer
    process-wide configuration, and never unsets it.
    """
    fakelib.set_config("HTTP_HEADER", f"Authorization: Bearer {item['token']}")
    return fakelib.read(item["url"])


def plain_read(item: Item) -> dict[str, Any]:
    """Task B: reads public data from provider-b; must send no auth header."""
    return fakelib.read(item["url"])


def worker_pid(item: Item) -> int:
    return os.getpid()


def read_env(item: Item) -> str | None:
    return os.environ.get(item["name"])


BEHAVIOURS = {
    "measure": measure,
    "measure_under_memory_budget": measure_under_memory_budget,
    "crash_natively": crash_natively,
    "raise_memory_error": raise_memory_error,
    "killed_by_oom": killed_by_oom,
    "bad_input": bad_input,
    "authenticate_then_read": authenticate_then_read,
    "plain_read": plain_read,
    "worker_pid": worker_pid,
    "read_env": read_env,
}


def dispatch(item: Item) -> Any:
    """Single entry point so one batch can mix behaviours: ``item["do"]`` picks."""
    return BEHAVIOURS[item["do"]](item)


def _is_alive(pid: int) -> bool:
    """Neighbours killed mid-task never clean up their ledger entry; skip them."""
    if pid == os.getpid():
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True
