"""Singleton daemon bookkeeping: a lock file, a PID file, and stale-PID detection.

Many client sessions may try to start the gateway at the same moment. The rule:

1. Take an exclusive ``flock`` on ``<pidfile>.lock`` (so only one starter
   decides at a time).
2. Inspect the PID file. If it names a live process whose command line still
   carries our marker, reuse it.
3. Otherwise (no file, unreadable file, dead PID, or a PID the OS has since
   handed to an unrelated program) spawn a new daemon and record it atomically.

Removing the file on shutdown is conditional: a process only deletes the PID
file if the file still names *that* process, so a slow-exiting old daemon
cannot erase its successor's record.
"""

from __future__ import annotations

import fcntl
import json
import os
import subprocess
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from enum import Enum
from pathlib import Path
from typing import Protocol

LOCK_POLL_SECONDS = 0.05
PS_TIMEOUT_SECONDS = 5


class PidState(Enum):
    ABSENT = "absent"  # no PID file
    CORRUPT = "corrupt"  # file exists but cannot be parsed
    STALE = "stale"  # recorded process is gone
    FOREIGN = "foreign"  # PID is alive but belongs to some other program now
    RUNNING = "running"  # our daemon is alive


@dataclass(frozen=True)
class PidRecord:
    pid: int
    marker: str
    started_at: float


class ProcessProbe(Protocol):
    def is_alive(self, pid: int) -> bool: ...

    def command_line(self, pid: int) -> str | None: ...


class OsProbe:
    """Asks the operating system. ``kill(pid, 0)`` sends nothing; it only checks."""

    def is_alive(self, pid: int) -> bool:
        if pid <= 0:
            return False
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True  # exists, but owned by another user
        return True

    def command_line(self, pid: int) -> str | None:
        result = subprocess.run(
            ["ps", "-o", "command=", "-p", str(pid)],
            capture_output=True,
            text=True,
            timeout=PS_TIMEOUT_SECONDS,
            check=False,
        )
        if result.returncode != 0:
            return None
        return result.stdout.strip() or None


def _parse(raw: str) -> PidRecord | None:
    try:
        data = json.loads(raw)
        record = PidRecord(int(data["pid"]), str(data["marker"]), float(data["started_at"]))
    except (json.JSONDecodeError, KeyError, TypeError, ValueError):
        # Bytes on disk we did not necessarily write: half-written or hand-edited.
        return None
    return record if record.pid > 0 else None


class PidFile:
    def __init__(self, path: Path, probe: ProcessProbe) -> None:
        self.path = path
        self.lock_path = path.with_name(path.name + ".lock")
        self._probe = probe

    def read(self) -> PidRecord | None:
        """The recorded daemon, or None when the file is missing or unparseable."""
        if not self.path.exists():
            return None
        return _parse(self.path.read_text(encoding="utf-8"))

    def inspect(self) -> tuple[PidState, PidRecord | None]:
        if not self.path.exists():
            return PidState.ABSENT, None
        record = self.read()
        if record is None:
            return PidState.CORRUPT, None
        match self._probe.is_alive(record.pid):
            case False:
                return PidState.STALE, record
            case _:
                command = self._probe.command_line(record.pid) or ""
                match record.marker in command:
                    case False:
                        return PidState.FOREIGN, record
                    case _:
                        return PidState.RUNNING, record

    def write(self, record: PidRecord) -> None:
        """Write atomically: readers see the old file or the new one, never half."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(asdict(record)), encoding="utf-8")
        os.replace(tmp, self.path)

    def release(self, pid: int) -> bool:
        """Delete the PID file only if it still names ``pid``."""
        with self.locked(timeout=5.0):
            record = self.read()
            if record is None or record.pid != pid:
                return False
            self.path.unlink()
            return True

    @contextmanager
    def locked(self, timeout: float) -> Iterator[None]:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock_path.open("a+", encoding="utf-8") as handle:
            deadline = time.monotonic() + timeout
            while True:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    # flock has no timeout parameter; polling is the portable option.
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"could not lock {self.lock_path}") from None
                    time.sleep(LOCK_POLL_SECONDS)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)


@dataclass(frozen=True)
class SingletonResult:
    pid: int
    started: bool
    previous: PidState


def ensure_singleton(
    pidfile: PidFile,
    marker: str,
    spawn: Callable[[], int],
    lock_timeout: float = 10.0,
) -> SingletonResult:
    """Return the running daemon's PID, spawning one if needed. Safe under races."""
    with pidfile.locked(lock_timeout):
        state, record = pidfile.inspect()
        match (state, record):
            case (PidState.RUNNING, PidRecord(pid=running_pid)):
                return SingletonResult(running_pid, started=False, previous=state)
            case _:
                pid = spawn()
                pidfile.write(PidRecord(pid=pid, marker=marker, started_at=time.time()))
                return SingletonResult(pid, started=True, previous=state)
