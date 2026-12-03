"""A fake STAC-style catalogue: a list of granule records and a search.

Search is a footprint intersection plus an inclusive datetime filter. A
catalogue footprint is not the data extent: a geographic bounding box around
a projected tile is looser than the tile, so a real search returns some
granules that turn out not to overlap the cell once clipped. Each granule
carries ``footprint_pad`` to model that looseness, and alignment has to cope
with the resulting near-misses rather than fail.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

import numpy as np
from numpy.typing import NDArray

from disturbance_etl.grid import GridSpec


@dataclass(frozen=True)
class Granule:
    id: str
    acquired: dt.datetime
    crs: str
    """Label only. In the example every grid shares one coordinate space."""
    grid: GridSpec
    status: NDArray[np.uint8] = field(repr=False)
    footprint_pad: int = 0
    """How far the catalogue footprint overstates the data extent on each side."""


def search(
    catalogue: list[Granule],
    cell: GridSpec,
    start: dt.datetime,
    end: dt.datetime,
) -> list[Granule]:
    """Granules whose catalogue footprint overlaps the cell and whose time is in [start, end]."""
    if start > end:
        raise ValueError(f"start {start} is after end {end}")
    hits = [
        g
        for g in catalogue
        if start <= g.acquired <= end and cell.intersects(g.grid, pad=g.footprint_pad)
    ]
    return sorted(hits, key=lambda g: g.acquired)
