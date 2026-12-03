import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from toolgate.pidfile import (
    OsProbe,
    PidFile,
    PidRecord,
    PidState,
    ensure_singleton,
)

MARKER = "toolgate-daemon-test"


class FakeProbe:
    """Pretend process table: pid -> command line."""

    def __init__(self, table: dict[int, str]) -> None:
        self.table = table

    def is_alive(self, pid: int) -> bool:
        return pid in self.table

    def command_line(self, pid: int) -> str | None:
        return self.table.get(pid)


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "run" / "gateway.pid"


def _write(path: Path, pid: int, marker: str = MARKER) -> None:
    PidFile(path, FakeProbe({})).write(PidRecord(pid, marker, 0.0))


def test_absent(path):
    assert PidFile(path, FakeProbe({})).inspect() == (PidState.ABSENT, None)


@pytest.mark.parametrize(
    "content",
    [
        "",
        "12345",
        "{not json",
        '{"pid": "x"}',
        '{"pid": -4, "marker": "m", "started_at": 0}',
    ],
)
def test_corrupt(path, content):
    path.parent.mkdir(parents=True)
    path.write_text(content, encoding="utf-8")
    assert PidFile(path, FakeProbe({})).inspect() == (PidState.CORRUPT, None)


def test_stale_when_process_is_gone(path):
    _write(path, 4242)
    state, record = PidFile(path, FakeProbe({})).inspect()
    assert state is PidState.STALE
    assert record.pid == 4242


def test_foreign_when_pid_was_reused(path):
    _write(path, 4242)
    state, _ = PidFile(path, FakeProbe({4242: "/usr/bin/some-editor"})).inspect()
    assert state is PidState.FOREIGN


def test_running_when_marker_matches(path):
    _write(path, 4242)
    state, _ = PidFile(
        path, FakeProbe({4242: f"python -m gate --tag {MARKER}"})
    ).inspect()
    assert state is PidState.RUNNING


def test_write_is_atomic_and_leaves_no_temp_files(path):
    pidfile = PidFile(path, FakeProbe({}))
    pidfile.write(PidRecord(1, MARKER, 1.5))
    pidfile.write(PidRecord(2, MARKER, 2.5))
    assert json.loads(path.read_text(encoding="utf-8"))["pid"] == 2
    assert sorted(p.name for p in path.parent.iterdir()) == ["gateway.pid"]


def test_release_only_removes_our_own_record(path):
    pidfile = PidFile(path, FakeProbe({}))
    _write(path, 200)  # a successor has already taken over
    assert pidfile.release(100) is False
    assert path.exists()
    assert pidfile.release(200) is True
    assert not path.exists()
    assert pidfile.release(200) is False  # idempotent


def test_lock_times_out_while_held(path):
    holder = PidFile(path, FakeProbe({}))
    contender = PidFile(path, FakeProbe({}))
    with holder.locked(timeout=1.0):
        with pytest.raises(TimeoutError):
            with contender.locked(timeout=0.1):
                pass
    with contender.locked(timeout=0.1):  # free again afterwards
        pass


def test_ensure_singleton_reuses_a_live_daemon(path):
    _write(path, 77)
    probe = FakeProbe({77: f"gate {MARKER}"})
    spawned = []
    result = ensure_singleton(
        PidFile(path, probe), MARKER, lambda: spawned.append(1) or 99
    )
    assert (result.pid, result.started, result.previous) == (
        77,
        False,
        PidState.RUNNING,
    )
    assert spawned == []


@pytest.mark.parametrize(
    ("setup", "previous"),
    [
        (None, PidState.ABSENT),
        ("garbage", PidState.CORRUPT),
        (77, PidState.STALE),
        (78, PidState.FOREIGN),
    ],
)
def test_ensure_singleton_replaces_anything_else(path, setup, previous):
    if setup == "garbage":
        path.parent.mkdir(parents=True)
        path.write_text("garbage", encoding="utf-8")
    elif setup is not None:
        _write(path, setup)
    probe = FakeProbe({78: "unrelated program", 99: f"gate {MARKER}"})
    pidfile = PidFile(path, probe)
    result = ensure_singleton(pidfile, MARKER, lambda: 99)
    assert (result.pid, result.started, result.previous) == (99, True, previous)
    assert pidfile.inspect()[0] is PidState.RUNNING


def test_concurrent_starters_spawn_exactly_once(path):
    probe = FakeProbe({})
    spawns: list[int] = []

    def spawn() -> int:
        pid = 1000 + len(spawns)
        spawns.append(pid)
        probe.table[pid] = f"gate {MARKER}"
        return pid

    results = []
    threads = [
        threading.Thread(
            target=lambda: results.append(
                ensure_singleton(PidFile(path, probe), MARKER, spawn)
            )
        )
        for _ in range(8)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert spawns == [1000]
    assert {r.pid for r in results} == {1000}
    assert sum(r.started for r in results) == 1


def test_real_process_goes_stale_after_it_dies(path):
    child = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)", MARKER],
        stdin=subprocess.DEVNULL,
    )
    try:
        pidfile = PidFile(path, OsProbe())
        pidfile.write(PidRecord(child.pid, MARKER, 0.0))
        assert pidfile.inspect()[0] is PidState.RUNNING
        pidfile.write(PidRecord(child.pid, "some-other-marker", 0.0))
        assert pidfile.inspect()[0] is PidState.FOREIGN
        pidfile.write(PidRecord(child.pid, MARKER, 0.0))
    finally:
        child.kill()
        child.wait()
    assert pidfile.inspect()[0] is PidState.STALE


def test_os_probe_rejects_nonsense_pids():
    probe = OsProbe()
    assert probe.is_alive(0) is False
    assert probe.is_alive(-1) is False
    assert probe.is_alive(os.getpid()) is True
