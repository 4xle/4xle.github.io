"""A seeded, synthetic month of satellite passes over a 3 x 2 block of grid cells.

Nothing here is real imagery. A fine "ground truth" status raster is defined
for each pass date from a few scripted events, and each granule samples it at
its own resolution and extent, with a random cloud patch of no-data.

Layout (cells are 32 x 32 pixels at resolution 30, so 960 units across)::

        c0        c1        c2
    r0  clear-cut thinning  edge of track B, plus a near-miss granule
    r1  false     fire      nothing at all -> empty sentinel
        alarm

Tracks: A (res 30) covers c0-c1, three passes; B (res 15, finer) covers row
r0 from mid-c0 into c2, three passes; C (res 60, coarser) covers row r1
c0-c1, one pass. One extra A pass falls before the month and must be
filtered out.
"""

from __future__ import annotations

import datetime as dt

import numpy as np
from numpy.typing import NDArray

from disturbance_etl.catalogue import Granule
from disturbance_etl.grid import GridSpec, mode_downsample
from disturbance_etl.pipeline import Cell, RunConfig

RES = 30
CELL_PX = 32
CELL_SPAN = RES * CELL_PX  # 960
FINE = 15
WORLD_TOP = 2 * CELL_SPAN  # 1920
WORLD_WIDTH = 3600  # wider than the grid so the near-miss granule has truth to sample
MONTH = RunConfig(
    start=dt.datetime(2026, 5, 1, 0, 1),
    end=dt.datetime(2026, 5, 31, 23, 59),
)


def cells() -> list[Cell]:
    return [
        Cell(
            f"r{r}c{c}",
            GridSpec(c * CELL_SPAN, WORLD_TOP - r * CELL_SPAN, RES, CELL_PX, CELL_PX),
        )
        for r in range(2)
        for c in range(3)
    ]


def _box(
    truth: NDArray[np.uint8], x0: int, x1: int, y0: int, y1: int, code: int
) -> None:
    """Paint world box [x0, x1) x [y0, y1) (y measured upwards) on the fine raster."""
    truth[
        (WORLD_TOP - y1) // FINE : (WORLD_TOP - y0) // FINE, x0 // FINE : x1 // FINE
    ] = code


def truth_on(day: dt.date) -> NDArray[np.uint8]:
    """Ground-truth status codes on the fine lattice for one pass date."""
    truth = np.zeros((WORLD_TOP // FINE, WORLD_WIDTH // FINE), dtype=np.uint8)
    d = day.day

    # r0c0: a clear-cut walks the >= 50 % lifecycle: first -> provisional -> confirmed -> finished
    clear = 0 if d < 5 else 4 if d < 13 else 5 if d < 20 else 6 if d < 26 else 8
    _box(truth, 300, 600, 1500, 1800, clear)

    # r0c1: thinning walks the < 50 % lifecycle and is still ongoing at month end
    thin = 0 if d < 6 else 1 if d < 12 else 2 if d < 20 else 3
    _box(truth, 1200, 1500, 1300, 1700, thin)

    # r1c0: a false alarm, seen once as a first detection, then gone
    _box(truth, 180, 420, 300, 540, 1 if 13 <= d <= 16 else 0)

    # r1c1: a fire, confirmed >= 50 % from the 10th
    _box(truth, 1110, 1710, 210, 600, 6 if d >= 10 else 0)
    return truth


def _granule(
    gid: str,
    when: dt.datetime,
    crs: str,
    grid: GridSpec,
    rng: np.random.Generator,
    footprint_pad: int = 0,
) -> Granule:
    truth = truth_on(when.date())
    f = grid.res // FINE
    r0, c0 = (WORLD_TOP - grid.top) // FINE, grid.left // FINE
    fine = truth[r0 : r0 + grid.height * f, c0 : c0 + grid.width * f]
    status = mode_downsample(fine, f) if f > 1 else fine.copy()

    # one rectangular cloud per granule
    h, w = status.shape
    ch, cw = rng.integers(h // 8, h // 4 + 1), rng.integers(w // 8, w // 4 + 1)
    cr, cc = rng.integers(0, h - ch + 1), rng.integers(0, w - cw + 1)
    status[cr : cr + ch, cc : cc + cw] = 255
    return Granule(gid, when, crs, grid, status, footprint_pad)


def catalogue(seed: int = 7, corrupt_cell: str | None = None) -> list[Granule]:
    """All granules for the month (plus one from April). ``corrupt_cell`` adds a malformed one."""
    rng = np.random.default_rng(seed)
    track_a = GridSpec(0, WORLD_TOP, RES, 2 * CELL_PX, 2 * CELL_PX)
    track_b = GridSpec(480, WORLD_TOP, FINE, 1920 // FINE, CELL_SPAN // FINE)
    track_c = GridSpec(0, CELL_SPAN, 60, 1920 // 60, CELL_SPAN // 60)
    near_miss = GridSpec(2880, WORLD_TOP, RES, 16, 16)

    items: list[Granule] = []
    for day in (3, 13, 23):
        items.append(
            _granule(
                f"A-2026-05-{day:02d}",
                dt.datetime(2026, 5, day, 16, 40),
                "zone-A",
                track_a,
                rng,
            )
        )
    for day in (8, 18, 28):
        items.append(
            _granule(
                f"B-2026-05-{day:02d}",
                dt.datetime(2026, 5, day, 16, 20),
                "zone-B",
                track_b,
                rng,
            )
        )
    items.append(
        _granule(
            "C-2026-05-15", dt.datetime(2026, 5, 15, 17, 5), "zone-C", track_c, rng
        )
    )
    items.append(
        _granule(
            "A-2026-04-28", dt.datetime(2026, 4, 28, 16, 40), "zone-A", track_a, rng
        )
    )
    items.append(
        _granule(
            "N-2026-05-20",
            dt.datetime(2026, 5, 20, 16, 0),
            "zone-B",
            near_miss,
            rng,
            footprint_pad=60,  # its footprint reaches into r0c2; its data does not
        )
    )

    if corrupt_cell is not None:
        # A malformed granule well inside one cell, so only that cell sees it.
        cell = next(c.grid for c in cells() if c.label == corrupt_cell)
        grid = GridSpec(cell.left + 4 * RES, cell.top - 4 * RES, RES, 16, 16)
        bad = np.zeros((15, 16), dtype=np.uint8)  # one row short of its grid
        items.append(
            Granule("X-2026-05-21", dt.datetime(2026, 5, 21, 16, 0), "zone-A", grid, bad)
        )
    return items


def landcover(cell: Cell) -> NDArray[np.uint8]:
    """Mostly evergreen forest (42) with a diagonal band of pasture (81)."""
    rows, cols = np.indices(cell.grid.shape)
    lc = np.full(cell.grid.shape, 42, dtype=np.uint8)
    lc[np.abs(rows - cols) < 4] = 81
    return lc
