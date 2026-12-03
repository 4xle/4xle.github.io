"""Monthly index rasters: a ``.npy`` grid plus a small JSON sidecar.

Layout (Hive-style month partitions)::

    index/year=2024/month=03/index_202403.npy
    index/year=2024/month=03/index_202403.json   # grid + nodata

The index is a ratio in [0, 1]. Zero is a legitimate value (bare ground,
water), so "no data" uses a sentinel far outside the valid range.
"""

from __future__ import annotations

import hashlib
import io
import json
from dataclasses import dataclass

import numpy as np

from monthly_index.bucket import LocalBucket
from monthly_index.months import Month

NODATA = -9999.0
PREFIX = "index/"


class RasterFormatError(Exception):
    """A raster object exists but cannot be used."""


@dataclass(frozen=True)
class GridSpec:
    """North-up grid: ``origin`` is the top-left corner in projected metres."""

    origin_x: float
    origin_y: float
    pixel_size: float
    width: int
    height: int

    def pixel_centres(self) -> tuple[np.ndarray, np.ndarray]:
        cols = self.origin_x + (np.arange(self.width) + 0.5) * self.pixel_size
        rows = self.origin_y - (np.arange(self.height) + 0.5) * self.pixel_size
        return np.meshgrid(cols, rows)


@dataclass(frozen=True)
class Raster:
    values: np.ndarray
    grid: GridSpec
    nodata: float

    def valid(self) -> np.ndarray:
        return np.isfinite(self.values) & (self.values != self.nodata)


def raster_keys(month: Month) -> tuple[str, str]:
    base = (
        f"{PREFIX}year={month.year:04d}/month={month.month:02d}/index_{month.compact}"
    )
    return f"{base}.npy", f"{base}.json"


def write_raster(bucket: LocalBucket, month: Month, raster: Raster) -> None:
    data_key, meta_key = raster_keys(month)
    buffer = io.BytesIO()
    np.save(buffer, raster.values.astype(np.float32), allow_pickle=False)
    meta = {
        "origin_x": raster.grid.origin_x,
        "origin_y": raster.grid.origin_y,
        "pixel_size": raster.grid.pixel_size,
        "width": raster.grid.width,
        "height": raster.grid.height,
        "nodata": raster.nodata,
    }
    # Data first, sidecar last: a month only counts as present once both exist.
    bucket.put(data_key, buffer.getvalue())
    bucket.put(meta_key, json.dumps(meta, sort_keys=True).encode("utf-8"))


def fingerprint(data: bytes, meta: bytes) -> str:
    digest = hashlib.sha256()
    digest.update(data)
    digest.update(b"\x00")
    digest.update(meta)
    return digest.hexdigest()[:16]


def read_raster(bucket: LocalBucket, month: Month) -> tuple[Raster, str]:
    """Load a month's raster and the fingerprint of the bytes actually read."""
    data_key, meta_key = raster_keys(month)
    data, meta_bytes = bucket.get(data_key), bucket.get(meta_key)
    try:
        values = np.load(io.BytesIO(data), allow_pickle=False)
        meta = json.loads(meta_bytes)
        grid = GridSpec(
            origin_x=float(meta["origin_x"]),
            origin_y=float(meta["origin_y"]),
            pixel_size=float(meta["pixel_size"]),
            width=int(meta["width"]),
            height=int(meta["height"]),
        )
        nodata = float(meta["nodata"])
    except (ValueError, KeyError, OSError) as exc:
        raise RasterFormatError(f"{month}: unreadable raster ({exc})") from exc
    if values.shape != (grid.height, grid.width):
        raise RasterFormatError(
            f"{month}: shape {values.shape} does not match sidecar "
            f"({grid.height}, {grid.width})"
        )
    return Raster(values=values, grid=grid, nodata=nodata), fingerprint(
        data, meta_bytes
    )
