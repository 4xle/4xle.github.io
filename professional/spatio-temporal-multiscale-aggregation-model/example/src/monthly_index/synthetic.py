"""Deterministic synthetic data: a small grid, four parcels, ~9 years of months.

The index follows a seasonal curve with spatial texture and noise. A lake is
genuinely zero (valid data, not missing). Each month a random "cloud" patch is
written as nodata. From ``DISTURBANCE_FROM`` one parcel loses 60% of its index
in a corner, which the assessments should flag.
"""

from __future__ import annotations

import math

import numpy as np

from monthly_index.bucket import LocalBucket
from monthly_index.months import Month, month_range
from monthly_index.raster import NODATA, GridSpec, Raster, write_raster
from monthly_index.zonal import Parcel, Polygon

GRID = GridSpec(
    origin_x=500_000.0, origin_y=4_200_000.0, pixel_size=30.0, width=64, height=64
)
DISTURBANCE_FROM = Month(2024, 3)
SEED = 7


def _box(x0: float, y0: float, x1: float, y1: float) -> tuple[tuple[float, float], ...]:
    return ((x0, y0), (x1, y0), (x1, y1), (x0, y1))


def _px(col: float, row: float) -> tuple[float, float]:
    return GRID.origin_x + col * GRID.pixel_size, GRID.origin_y - row * GRID.pixel_size


def parcels() -> list[Parcel]:
    def box(
        c0: float, r0: float, c1: float, r1: float
    ) -> tuple[tuple[float, float], ...]:
        (x0, y0), (x1, y1) = _px(c0, r1), _px(c1, r0)
        return _box(x0, y0, x1, y1)

    triangle = (_px(36, 4), _px(60, 4), _px(48, 28))
    return [
        Parcel("parcel-001", (Polygon(box(4, 4, 28, 28)),)),
        Parcel("parcel-002", (Polygon(triangle),)),
        Parcel(
            "parcel-003", (Polygon(box(4, 36, 30, 60), holes=(box(12, 44, 20, 52),)),)
        ),
        Parcel(
            "parcel-004", (Polygon(box(36, 36, 48, 48)), Polygon(box(46, 46, 60, 60)))
        ),
    ]


def _texture(rng: np.random.Generator) -> np.ndarray:
    rows, cols = np.mgrid[0 : GRID.height, 0 : GRID.width]
    smooth = 0.75 + 0.1 * np.sin(cols / 9.0) * np.cos(rows / 11.0)
    return smooth + rng.normal(0.0, 0.02, size=smooth.shape)


def make_month(month: Month, texture: np.ndarray) -> Raster:
    rng = np.random.default_rng(SEED * 100_000 + month.year * 12 + month.month)
    season = 0.55 + 0.4 * math.sin((month.month - 4) / 12.0 * 2 * math.pi)
    weather = rng.normal(1.0, 0.05)  # year-to-year variation shared by the whole grid
    values = np.clip(
        texture * season * weather + rng.normal(0.0, 0.03, texture.shape), 0.0, 1.0
    )
    values[38:46, 38:44] = 0.0  # lake inside parcel-004: valid zeros
    if month >= DISTURBANCE_FROM:
        values[48:60, 20:30] *= 0.4  # disturbance in the corner of parcel-003
    r, c = rng.integers(0, GRID.height - 10), rng.integers(0, GRID.width - 10)
    values[r : r + 10, c : c + 10] = NODATA  # a cloud patch
    return Raster(values=values.astype(np.float32), grid=GRID, nodata=NODATA)


def populate(bucket: LocalBucket, start: Month, end: Month) -> None:
    texture = _texture(np.random.default_rng(SEED))
    for month in month_range(start, end):
        write_raster(bucket, month, make_month(month, texture))
