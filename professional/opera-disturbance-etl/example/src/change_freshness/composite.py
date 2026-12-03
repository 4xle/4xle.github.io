"""Combining yearly vintages into one most-recent-change-wins view.

Vintages arrive independently and the current year is always partial, so a
missing or malformed year is an expected state, not an error. It is skipped
and reported, and the rest of the answer still stands.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from change_freshness.layers import NOT_A_DATE, ChangeLayers, DistLayers, reclassify


@dataclass(frozen=True)
class Vintage:
    year: int
    layers: DistLayers | None
    """``None`` when the year's tiles are not available (yet)."""


@dataclass(frozen=True)
class CompositeResult:
    change: ChangeLayers
    fraction_by_year: dict[int, float]
    """Confirmed fraction per year over one shared denominator.

    A pixel disturbed in two years counts in both, so the values can sum to
    more than the union fraction; they never sum to less.
    """
    skipped: dict[int, str]


def composite_vintages(
    vintages: list[Vintage], polygon: NDArray[np.bool_]
) -> CompositeResult:
    """Merge vintages so each pixel keeps its most recent confirmed change."""
    usable: list[tuple[int, ChangeLayers]] = []
    skipped: dict[int, str] = {}
    for vintage in sorted(vintages, key=lambda v: v.year):
        if vintage.layers is None:
            skipped[vintage.year] = "not available"
        elif vintage.layers.shape != polygon.shape:
            skipped[vintage.year] = (
                f"grid mismatch: {vintage.layers.shape} != {polygon.shape}"
            )
        else:
            usable.append((vintage.year, reclassify(vintage.layers)))

    if not usable:
        raise ValueError(f"no usable vintages; skipped: {skipped}")

    valid = np.zeros(polygon.shape, dtype=bool)
    confirmed = np.zeros(polygon.shape, dtype=bool)
    change_date = np.full(polygon.shape, NOT_A_DATE)
    confidence = np.zeros(polygon.shape, dtype=np.int16)
    for _, layer in usable:
        valid |= layer.valid
        # Replace only when strictly newer (ties keep the earlier vintage).
        # Comparisons with NaT are False, so the first confirmed year always lands.
        newer = layer.confirmed & ~(change_date >= layer.change_date)
        confirmed |= layer.confirmed
        change_date = np.where(newer, layer.change_date, change_date)
        confidence = np.where(newer, layer.confidence, confidence)

    n_valid = int((polygon & valid).sum())
    fraction_by_year = {
        year: (int((polygon & layer.confirmed).sum()) / n_valid if n_valid else 0.0)
        for year, layer in usable
    }
    merged = ChangeLayers(
        valid=valid, confirmed=confirmed, change_date=change_date, confidence=confidence
    )
    return CompositeResult(
        change=merged, fraction_by_year=fraction_by_year, skipped=skipped
    )
