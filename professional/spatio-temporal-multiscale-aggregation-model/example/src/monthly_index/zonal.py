"""Per-parcel zonal statistics.

A pixel belongs to a parcel when its centre falls inside the parcel (even-odd
rule, so holes work). A parcel may be several polygons; overlapping parts are
counted once because the masks are unioned before any statistics are taken.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from monthly_index.raster import GridSpec, Raster

Ring = tuple[tuple[float, float], ...]


@dataclass(frozen=True)
class Polygon:
    exterior: Ring
    holes: tuple[Ring, ...] = ()


@dataclass(frozen=True)
class Parcel:
    parcel_id: str
    polygons: tuple[Polygon, ...]


@dataclass(frozen=True)
class ZonalStats:
    covered_pixels: int
    valid_pixels: int
    mean: float | None
    std: float | None


def ring_contains(ring: Ring, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    """Vectorised even-odd ray cast: which points lie inside ``ring``."""
    inside = np.zeros(xs.shape, dtype=bool)
    count = len(ring)
    for i in range(count):
        (x1, y1), (x2, y2) = ring[i], ring[(i + 1) % count]
        if y1 == y2:
            continue  # a horizontal edge never crosses a horizontal ray
        crosses = (y1 > ys) != (y2 > ys)
        x_at_y = x1 + (ys - y1) * (x2 - x1) / (y2 - y1)
        inside ^= crosses & (xs < x_at_y)
    return inside


def parcel_mask(parcel: Parcel, grid: GridSpec) -> np.ndarray:
    xs, ys = grid.pixel_centres()
    mask = np.zeros((grid.height, grid.width), dtype=bool)
    for polygon in parcel.polygons:
        part = ring_contains(polygon.exterior, xs, ys)
        for hole in polygon.holes:
            part &= ~ring_contains(hole, xs, ys)
        mask |= part
    return mask


def zonal_stats(raster: Raster, mask: np.ndarray) -> ZonalStats:
    if mask.shape != raster.values.shape:
        raise ValueError(
            f"mask shape {mask.shape} != raster shape {raster.values.shape}"
        )
    selected = raster.values[mask & raster.valid()].astype(np.float64)
    covered = int(mask.sum())
    match selected.size:
        case 0:
            return ZonalStats(
                covered_pixels=covered, valid_pixels=0, mean=None, std=None
            )
        case valid:
            return ZonalStats(
                covered_pixels=covered,
                valid_pixels=int(valid),
                mean=float(selected.mean()),
                std=float(selected.std()),
            )


@dataclass
class MaskCache:
    """Rasterising a parcel is the expensive step and the grid rarely changes."""

    _masks: dict[tuple[str, GridSpec], np.ndarray] = field(default_factory=dict)

    def get(self, parcel: Parcel, grid: GridSpec) -> np.ndarray:
        key = (parcel.parcel_id, grid)
        if key not in self._masks:
            self._masks[key] = parcel_mask(parcel, grid)
        return self._masks[key]
