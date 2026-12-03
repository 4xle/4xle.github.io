from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from monthly_index.bucket import LocalBucket
from monthly_index.raster import NODATA, GridSpec, Raster

SMALL_GRID = GridSpec(
    origin_x=0.0, origin_y=100.0, pixel_size=10.0, width=10, height=10
)


@pytest.fixture
def bucket(tmp_path: Path) -> LocalBucket:
    return LocalBucket(tmp_path / "bucket")


def constant_raster(value: float, grid: GridSpec = SMALL_GRID) -> Raster:
    values = np.full((grid.height, grid.width), value, dtype=np.float32)
    return Raster(values=values, grid=grid, nodata=NODATA)
