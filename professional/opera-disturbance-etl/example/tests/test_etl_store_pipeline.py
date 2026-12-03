from __future__ import annotations

import datetime as dt
import time
from pathlib import Path

import numpy as np
import pytest
from disturbance_etl import NODATA
from disturbance_etl.catalogue import Granule, search
from disturbance_etl.grid import GridSpec
from disturbance_etl.pipeline import Cell, Outcome, RunConfig, process_cell, run
from disturbance_etl.store import (
    LocalObjectStore,
    Uploader,
    UploadError,
    marker_key,
    object_key,
)
from disturbance_etl.synthetic import MONTH, catalogue, cells, landcover

# --- catalogue -------------------------------------------------------------

CELL = GridSpec(0, 120, 30, 4, 4)
START, END = dt.datetime(2026, 5, 1, 0, 1), dt.datetime(2026, 5, 31, 23, 59)


def granule(
    gid: str, when: dt.datetime, grid: GridSpec = CELL, pad: int = 0
) -> Granule:
    return Granule(
        gid, when, "zone", grid, np.zeros(grid.shape, dtype=np.uint8), footprint_pad=pad
    )


def test_search_date_edges_are_inclusive_and_sorted() -> None:
    items = [
        granule("late", END),
        granule("early", START),
        granule("before", START - dt.timedelta(minutes=1)),
        granule("after", END + dt.timedelta(minutes=1)),
    ]
    assert [g.id for g in search(items, CELL, START, END)] == ["early", "late"]


def test_search_spatial_filter_and_footprint_pad() -> None:
    beside = GridSpec(120, 120, 30, 2, 2)  # shares an edge only
    items = [granule("tight", START, beside), granule("loose", START, beside, pad=30)]
    assert [g.id for g in search(items, CELL, START, END)] == ["loose"]


def test_search_rejects_inverted_window() -> None:
    with pytest.raises(ValueError, match="after end"):
        search([], CELL, END, START)


# --- store -----------------------------------------------------------------


def test_key_and_marker_format() -> None:
    key = object_key("monthly", "r0c0", "2026-05-31", "status")
    assert key == "monthly/r0c0/2026-05-31/status__r0c0__2026-05-31.npy"
    assert (
        marker_key(key)
        == "monthly/r0c0/2026-05-31/success_status__r0c0__2026-05-31.txt"
    )


def test_object_without_marker_is_incomplete(tmp_path: Path) -> None:
    store = LocalObjectStore(tmp_path / "store")
    key = "p/c/d/x__c__d.npy"
    store.path(key).parent.mkdir(parents=True)
    store.path(key).write_bytes(b"half-finished")
    assert not store.is_complete(key)


def test_put_file_writes_object_then_marker(tmp_path: Path) -> None:
    src = tmp_path / "src.bin"
    src.write_bytes(b"12345")
    store = LocalObjectStore(tmp_path / "store")
    store.put_file(src, "p/c/d/x__c__d.npy")
    assert store.is_complete("p/c/d/x__c__d.npy")
    assert store.path(marker_key("p/c/d/x__c__d.npy")).read_text() == "5"
    assert not list((tmp_path / "store").rglob("*.partial"))


class SlowStore(LocalObjectStore):
    def put_file(self, src: Path, key: str) -> None:
        time.sleep(0.05)
        super().put_file(src, key)


class BrokenStore(LocalObjectStore):
    def __init__(self, root: Path, fail_on: str) -> None:
        super().__init__(root)
        self.fail_on = fail_on

    def put_file(self, src: Path, key: str) -> None:
        if self.fail_on in key:
            raise OSError("simulated network failure")
        super().put_file(src, key)


def test_uploader_waits_for_slow_uploads(tmp_path: Path) -> None:
    src = tmp_path / "src.bin"
    src.write_bytes(b"x")
    store = SlowStore(tmp_path / "store")
    with Uploader(store) as up:
        for i in range(4):
            up.submit(src, f"p/c/d/k{i}__c__d.npy")
    assert all(store.is_complete(f"p/c/d/k{i}__c__d.npy") for i in range(4))


def test_uploader_raises_when_any_upload_fails(tmp_path: Path) -> None:
    src = tmp_path / "src.bin"
    src.write_bytes(b"x")
    store = BrokenStore(tmp_path / "store", fail_on="bad")
    with pytest.raises(UploadError, match="1 upload"):
        with Uploader(store) as up:
            up.submit(src, "p/c/d/good__c__d.npy")
            up.submit(src, "p/c/d/bad__c__d.npy")
    assert store.is_complete("p/c/d/good__c__d.npy")
    assert not store.is_complete("p/c/d/bad__c__d.npy")


# --- pipeline --------------------------------------------------------------


def by_cell(reports: list) -> dict:
    return {r.cell: r for r in reports}


def keys_for(label: str, cfg: RunConfig = MONTH) -> list[str]:
    return [
        object_key(cfg.prefix, label, cfg.date, n) for n in ("status", "status_forest")
    ]


def test_empty_cell_writes_nodata_sentinel_to_both_keys(tmp_path: Path) -> None:
    store = LocalObjectStore(tmp_path)
    cell = next(c for c in cells() if c.label == "r1c2")
    report = process_cell(cell, catalogue(), landcover, store, MONTH)
    assert report.outcome is Outcome.EMPTY
    for key in keys_for("r1c2"):
        assert store.is_complete(key)
        arr = np.load(store.path(key))
        assert arr.shape == cell.grid.shape
        assert (arr == NODATA).all()


def test_failing_cell_does_not_abort_the_others(tmp_path: Path) -> None:
    store = LocalObjectStore(tmp_path)
    reports = by_cell(
        run(cells(), catalogue(corrupt_cell="r1c1"), landcover, store, MONTH)
    )
    assert reports["r1c1"].outcome is Outcome.FAILED
    assert "does not match its grid" in reports["r1c1"].notes[0]
    assert not any(store.is_complete(k) for k in keys_for("r1c1"))
    others = {k: r.outcome for k, r in reports.items() if k != "r1c1"}
    assert others == {
        "r0c0": Outcome.WRITTEN,
        "r0c1": Outcome.WRITTEN,
        "r0c2": Outcome.WRITTEN,
        "r1c0": Outcome.WRITTEN,
        "r1c2": Outcome.EMPTY,
    }


def test_rerun_skips_complete_cells_and_retries_failed(tmp_path: Path) -> None:
    store = LocalObjectStore(tmp_path)
    items = catalogue(corrupt_cell="r1c1")
    run(cells(), items, landcover, store, MONTH)
    second = by_cell(run(cells(), items, landcover, store, MONTH))
    assert second.pop("r1c1").outcome is Outcome.FAILED
    assert {r.outcome for r in second.values()} == {Outcome.SKIPPED}


def test_missing_marker_forces_redo(tmp_path: Path) -> None:
    store = LocalObjectStore(tmp_path)
    run(cells(), catalogue(), landcover, store, MONTH)
    store.path(marker_key(keys_for("r0c0")[1])).unlink()
    again = by_cell(run(cells(), catalogue(), landcover, store, MONTH))
    assert again["r0c0"].outcome is Outcome.WRITTEN
    assert again["r0c1"].outcome is Outcome.SKIPPED


def test_near_miss_granule_becomes_a_note_not_a_failure(tmp_path: Path) -> None:
    store = LocalObjectStore(tmp_path)
    report = by_cell(run(cells(), catalogue(), landcover, store, MONTH))["r0c2"]
    assert report.outcome is Outcome.WRITTEN
    assert any(n.startswith("N-2026-05-20: no overlap") for n in report.notes)


def test_upload_failure_marks_cell_failed_without_marker(tmp_path: Path) -> None:
    store = BrokenStore(tmp_path, fail_on="status_forest__r0c0")
    reports = by_cell(run(cells(), catalogue(), landcover, store, MONTH))
    assert reports["r0c0"].outcome is Outcome.FAILED
    assert "UploadError" in reports["r0c0"].notes[0]
    assert not store.is_complete(keys_for("r0c0")[1])
    assert reports["r0c1"].outcome is Outcome.WRITTEN


def test_scratch_directory_is_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TMPDIR", str(tmp_path / "scratch"))
    (tmp_path / "scratch").mkdir()
    import tempfile

    monkeypatch.setattr(tempfile, "tempdir", None)
    run(cells(), catalogue(), landcover, LocalObjectStore(tmp_path / "store"), MONTH)
    assert not list((tmp_path / "scratch").iterdir())


def test_end_to_end_monthly_values(tmp_path: Path) -> None:
    store = LocalObjectStore(tmp_path)
    run(cells(), catalogue(), landcover, store, MONTH)

    def load(label: str, name: str = "status") -> np.ndarray:
        return np.load(store.path(object_key(MONTH.prefix, label, MONTH.date, name)))

    # clear-cut ends the month at 8 but composites to 6; thinning to 3;
    # the one-off false alarm survives as 1 through the max
    assert set(np.unique(load("r0c0"))) == {0, 6}
    assert set(np.unique(load("r0c1"))) == {0, 3}
    assert set(np.unique(load("r1c0"))) == {0, 1}
    assert NODATA in np.unique(load("r0c2"))

    forest = load("r0c0", "status_forest")
    lc = landcover(Cell("r0c0", next(c.grid for c in cells() if c.label == "r0c0")))
    assert (forest[lc == 81] == 0).all()
    assert np.array_equal(forest[lc == 42], load("r0c0")[lc == 42])

