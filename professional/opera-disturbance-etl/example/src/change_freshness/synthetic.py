"""Deterministic synthetic scenes shaped like DIST layers.

No real imagery is used anywhere in this package. Scenes are built from a
seed so tests, the demo and the animations all agree on the same pixels.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from enum import StrEnum

import numpy as np
from numpy.typing import NDArray

from change_freshness.layers import CONF_NODATA, DATE_EPOCH, STATUS_NODATA, DistLayers

STATUS_FIRST_DETECTION = 1
STATUS_CONFIRMED_MINOR = 3
STATUS_CONFIRMED_MAJOR = 6


class Scene(StrEnum):
    QUIET = "quiet"
    CLEARING = "clearing"
    THINNING = "thinning"


@dataclass(frozen=True)
class SceneSpec:
    shape: tuple[int, int]
    as_of: dt.date
    seed: int


def rasterise_polygon(
    vertices: list[tuple[float, float]], shape: tuple[int, int]
) -> NDArray[np.bool_]:
    """Even-odd point-in-polygon test on pixel centres; vertices are (col, row)."""
    rows, cols = np.mgrid[0 : shape[0], 0 : shape[1]]
    y = rows + 0.5
    x = cols + 0.5
    inside = np.zeros(shape, dtype=bool)
    for (x0, y0), (x1, y1) in zip(vertices, vertices[1:] + vertices[:1], strict=True):
        if y0 == y1:
            continue
        crosses = (y0 > y) != (y1 > y)
        x_at_y = x0 + (y - y0) * (x1 - x0) / (y1 - y0)
        inside ^= crosses & (x < x_at_y)
    return inside


def days_since_epoch(day: dt.date) -> int:
    return int((np.datetime64(day, "D") - DATE_EPOCH).astype(np.int64))


def make_scene(kind: Scene, spec: SceneSpec) -> DistLayers:
    """Build one vintage of raw layers for a named scenario."""
    rng = np.random.default_rng(spec.seed)
    status = np.zeros(spec.shape, dtype=np.uint8)
    date_days = np.zeros(spec.shape, dtype=np.int16)
    confidence = np.zeros(spec.shape, dtype=np.int16)

    # Unconfirmed first detections everywhere: noise the pipeline must ignore.
    noise = rng.random(spec.shape) < 0.03
    status[noise] = STATUS_FIRST_DETECTION
    date_days[noise] = days_since_epoch(spec.as_of - dt.timedelta(days=20))
    confidence[noise] = rng.integers(5, 120, size=int(noise.sum()))

    # A cloud-shadow strip with no usable observations.
    status[:, -3:] = STATUS_NODATA
    date_days[:, -3:] = -1
    confidence[:, -3:] = CONF_NODATA

    if kind is Scene.CLEARING:
        h, w = spec.shape
        block = (slice(h // 5, h // 2), slice(w // 6, w // 2))
        status[block] = STATUS_CONFIRMED_MAJOR
        date_days[block] = days_since_epoch(spec.as_of - dt.timedelta(days=75))
        confidence[block] = rng.integers(1000, 2500, size=status[block].shape)
    elif kind is Scene.THINNING:
        thinned = (rng.random(spec.shape) < 0.12) & (status != STATUS_NODATA)
        status[thinned] = STATUS_CONFIRMED_MINOR
        ages = rng.integers(200, 500, size=int(thinned.sum()))
        date_days[thinned] = days_since_epoch(spec.as_of) - ages
        confidence[thinned] = rng.integers(400, 900, size=int(thinned.sum()))

    return DistLayers(status=status, date_days=date_days, confidence=confidence)
