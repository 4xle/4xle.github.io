from __future__ import annotations

import datetime as dt

import numpy as np
import pytest
from change_freshness.layers import DistLayers
from change_freshness.summary import SummaryRules
from change_freshness.synthetic import days_since_epoch
from change_freshness.tiers import DEFAULT_THRESHOLDS, ConfidenceTier

AS_OF = dt.date(2026, 6, 30)


def blank(shape: tuple[int, int] = (8, 8)) -> DistLayers:
    return DistLayers(
        status=np.zeros(shape, dtype=np.uint8),
        date_days=np.zeros(shape, dtype=np.int16),
        confidence=np.zeros(shape, dtype=np.int16),
    )


def mark(
    layers: DistLayers,
    where: tuple[slice, slice] | tuple[int, int],
    *,
    status: int,
    day: dt.date,
    conf: int,
) -> None:
    layers.status[where] = status
    layers.date_days[where] = days_since_epoch(day)
    layers.confidence[where] = conf


@pytest.fixture
def rules() -> SummaryRules:
    return SummaryRules(
        as_of=AS_OF,
        window_start=dt.date(2024, 1, 1),
        min_tier=ConfidenceTier.LOW,
        tiers=DEFAULT_THRESHOLDS,
    )
