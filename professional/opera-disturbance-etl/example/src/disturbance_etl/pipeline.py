"""One grid cell end to end, and a fan-out over many cells.

Each cell is independent: its own search, its own scratch directory, its
own outputs. A cell that fails is reported and the rest carry on.
"""

from __future__ import annotations

import datetime as dt
import tempfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from disturbance_etl import NODATA
from disturbance_etl.catalogue import Granule, search
from disturbance_etl.composite import composite_windowed
from disturbance_etl.forest import forest_mask, multiply_blockwise
from disturbance_etl.grid import GridSpec, NoOverlap, align_to
from disturbance_etl.store import LocalObjectStore, Uploader, object_key


@dataclass(frozen=True)
class Cell:
    label: str
    grid: GridSpec


@dataclass(frozen=True)
class RunConfig:
    start: dt.datetime
    end: dt.datetime
    prefix: str = "monthly"
    block: int = 16

    @property
    def date(self) -> str:
        return self.end.date().isoformat()


class Outcome(StrEnum):
    WRITTEN = "written"
    EMPTY = "empty"
    SKIPPED = "skipped"
    FAILED = "failed"


@dataclass
class CellReport:
    cell: str
    outcome: Outcome
    n_granules: int = 0
    notes: list[str] = field(default_factory=list)


def build_stack(
    granules: list[Granule], ref: GridSpec, path: Path, notes: list[str]
) -> NDArray[np.uint8]:
    """Align each granule onto ``ref`` and write it straight into one on-disk stack.

    Granules are handled one at a time so only one is ever in memory beside
    the stack. A granule that turns out not to overlap becomes a no-data band.
    """
    stack = np.lib.format.open_memmap(
        path, mode="w+", dtype=np.uint8, shape=(len(granules), *ref.shape)
    )
    for i, granule in enumerate(granules):
        try:
            stack[i] = align_to(granule.status, granule.grid, ref)
        except NoOverlap:
            stack[i] = NODATA
            notes.append(f"{granule.id}: no overlap after clipping, wrote no-data band")
    stack.flush()
    return stack


def process_cell(
    cell: Cell,
    catalogue: list[Granule],
    landcover: Callable[[Cell], NDArray[np.uint8]],
    store: LocalObjectStore,
    cfg: RunConfig,
) -> CellReport:
    keys = {
        name: object_key(cfg.prefix, cell.label, cfg.date, name)
        for name in ("status", "status_forest")
    }
    if all(store.is_complete(k) for k in keys.values()):
        return CellReport(cell.label, Outcome.SKIPPED)

    granules = search(catalogue, cell.grid, cfg.start, cfg.end)
    report = CellReport(cell.label, Outcome.WRITTEN, n_granules=len(granules))

    with tempfile.TemporaryDirectory(prefix=f"cell-{cell.label}-") as tmp:
        work = Path(tmp)
        with Uploader(store) as uploads:
            if not granules:
                # Readers expect an object for every cell and month, so write
                # an all-no-data sentinel to both keys instead of nothing.
                empty = work / "empty.npy"
                np.save(empty, np.full(cell.grid.shape, NODATA, dtype=np.uint8))
                for key in keys.values():
                    uploads.submit(empty, key)
                report.outcome = Outcome.EMPTY
            else:
                stack = build_stack(
                    granules, cell.grid, work / "stack.npy", report.notes
                )
                status = composite_windowed(stack, cfg.block)
                masked = multiply_blockwise(
                    status, forest_mask(landcover(cell)), cfg.block
                )
                for name, arr in (("status", status), ("status_forest", masked)):
                    np.save(work / f"{name}.npy", arr)
                    uploads.submit(work / f"{name}.npy", keys[name])
    return report


def run(
    cells: list[Cell],
    catalogue: list[Granule],
    landcover: Callable[[Cell], NDArray[np.uint8]],
    store: LocalObjectStore,
    cfg: RunConfig,
    workers: int = 4,
) -> list[CellReport]:
    """Process every cell; one cell's exception becomes that cell's FAILED report."""

    def guarded(cell: Cell) -> CellReport:
        try:
            return process_cell(cell, catalogue, landcover, store, cfg)
        except Exception as exc:  # noqa: BLE001 - isolation is the point
            return CellReport(
                cell.label, Outcome.FAILED, notes=[f"{type(exc).__name__}: {exc}"]
            )

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(guarded, cells))
