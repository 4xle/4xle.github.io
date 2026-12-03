"""The per-polygon answer: how much changed, how recently, how confidently."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from change_freshness.layers import ChangeLayers
from change_freshness.tiers import ConfidenceTier, TierThresholds, classify_tiers


@dataclass(frozen=True)
class SummaryRules:
    """Everything that shapes the answer, passed explicitly so results are reproducible."""

    as_of: dt.date
    window_start: dt.date
    min_tier: ConfidenceTier
    tiers: TierThresholds

    def __post_init__(self) -> None:
        if self.window_start > self.as_of:
            raise ValueError(
                f"window_start {self.window_start} is after as_of {self.as_of}"
            )


@dataclass(frozen=True)
class FreshnessSummary:
    n_valid: int
    """Pixels inside the polygon with usable data: the denominator."""
    n_changed: int
    """Qualifying pixels: confirmed, inside the window, at or above ``min_tier``."""
    change_fraction: float
    changed_by_tier: dict[str, int]
    """In-window confirmed pixels per tier, ignoring ``min_tier``, so the spread stays visible."""
    most_recent_change: dt.date | None
    days_since_latest: int | None
    median_days_since_change: float | None


def summarise_polygon(
    change: ChangeLayers, polygon: NDArray[np.bool_], rules: SummaryRules
) -> FreshnessSummary:
    """Reduce a polygon's pixels to one freshness record."""
    if polygon.shape != change.shape:
        raise ValueError(f"polygon shape {polygon.shape} != layer shape {change.shape}")

    inside = polygon & change.valid
    n_valid = int(inside.sum())

    start = np.datetime64(rules.window_start, "D")
    as_of = np.datetime64(rules.as_of, "D")
    # NaT compares False, so unconfirmed pixels drop out here without a special case.
    in_window = (
        inside
        & change.confirmed
        & (change.change_date >= start)
        & (change.change_date <= as_of)
    )

    tiers = classify_tiers(change.confidence, rules.tiers)
    qualifying = in_window & (tiers >= rules.min_tier)
    n_changed = int(qualifying.sum())

    changed_by_tier = {
        tier.name.lower(): int((in_window & (tiers == tier)).sum())
        for tier in (ConfidenceTier.LOW, ConfidenceTier.MEDIUM, ConfidenceTier.HIGH)
    }

    most_recent: dt.date | None = None
    days_since_latest: int | None = None
    median_days: float | None = None
    if n_changed > 0:
        ages = (as_of - change.change_date[qualifying]).astype(np.int64)
        days_since_latest = int(ages.min())
        median_days = float(np.median(ages))
        most_recent = rules.as_of - dt.timedelta(days=days_since_latest)

    return FreshnessSummary(
        n_valid=n_valid,
        n_changed=n_changed,
        change_fraction=n_changed / n_valid if n_valid else 0.0,
        changed_by_tier=changed_by_tier,
        most_recent_change=most_recent,
        days_since_latest=days_since_latest,
        median_days_since_change=median_days,
    )
