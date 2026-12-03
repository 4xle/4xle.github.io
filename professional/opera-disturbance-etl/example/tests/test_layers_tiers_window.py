from __future__ import annotations

import datetime as dt

import numpy as np
import pytest
from change_freshness.layers import DistLayers, decode_dates, reclassify
from change_freshness.tiers import (
    DEFAULT_THRESHOLDS,
    ConfidenceTier,
    TierThresholds,
    classify_tiers,
)
from change_freshness.window import LOOKBACK_CAP_DAYS, clamp_window_start
from conftest import AS_OF, blank, mark


def test_decode_dates_maps_epoch_offsets_and_sentinels() -> None:
    decoded = decode_dates(np.array([[1, 0, -1, 2007]], dtype=np.int16))
    assert decoded[0, 0] == np.datetime64("2021-01-01")
    assert np.isnat(decoded[0, 1]) and np.isnat(decoded[0, 2])
    assert decoded[0, 3] == np.datetime64("2026-06-30")


def test_only_confirmed_statuses_count_as_change() -> None:
    raw = blank((1, 9))
    for status in range(9):
        mark(raw, (0, status), status=status, day=AS_OF, conf=500)
    change = reclassify(raw)
    assert change.confirmed.tolist() == [[s in (3, 6) for s in range(9)]]
    assert np.isnat(change.change_date[0, 1])
    assert change.confidence[0, 1] == 0


def test_confirmed_without_date_is_not_change() -> None:
    raw = blank((1, 1))
    raw.status[0, 0] = 6
    raw.confidence[0, 0] = 1500
    assert not reclassify(raw).confirmed[0, 0]


def test_nodata_is_invalid_not_unchanged() -> None:
    raw = blank((1, 2))
    raw.status[0, 1] = 255
    assert reclassify(raw).valid.tolist() == [[True, False]]


def test_layer_shapes_must_agree() -> None:
    with pytest.raises(ValueError, match="shapes differ"):
        DistLayers(
            status=np.zeros((2, 2), dtype=np.uint8),
            date_days=np.zeros((2, 3), dtype=np.int16),
            confidence=np.zeros((2, 2), dtype=np.int16),
        )


@pytest.mark.parametrize(
    ("score", "tier"),
    [
        (-1, ConfidenceTier.NONE),
        (0, ConfidenceTier.NONE),
        (1, ConfidenceTier.LOW),
        (399, ConfidenceTier.LOW),
        (400, ConfidenceTier.MEDIUM),
        (999, ConfidenceTier.MEDIUM),
        (1000, ConfidenceTier.HIGH),
    ],
)
def test_tier_boundaries_are_inclusive_lower_bounds(
    score: int, tier: ConfidenceTier
) -> None:
    assert (
        classify_tiers(np.array([[score]], dtype=np.int16), DEFAULT_THRESHOLDS)[0, 0]
        == tier
    )


def test_thresholds_must_ascend() -> None:
    with pytest.raises(ValueError):
        TierThresholds(low=1, medium=1000, high=400)


def test_lookback_clamps_an_old_request() -> None:
    start = clamp_window_start(dt.date(2015, 1, 1), AS_OF, LOOKBACK_CAP_DAYS)
    assert start == AS_OF - dt.timedelta(days=1460)


def test_lookback_keeps_a_recent_request() -> None:
    assert clamp_window_start(dt.date(2025, 1, 1), AS_OF, LOOKBACK_CAP_DAYS) == dt.date(
        2025, 1, 1
    )


def test_lookback_boundary_is_exact() -> None:
    floor = AS_OF - dt.timedelta(days=LOOKBACK_CAP_DAYS)
    assert clamp_window_start(floor, AS_OF, LOOKBACK_CAP_DAYS) == floor
    assert (
        clamp_window_start(floor - dt.timedelta(days=1), AS_OF, LOOKBACK_CAP_DAYS) == floor
    )


def test_lookback_rejects_future_start_and_negative_window() -> None:
    with pytest.raises(ValueError):
        clamp_window_start(AS_OF + dt.timedelta(days=1), AS_OF, LOOKBACK_CAP_DAYS)
    with pytest.raises(ValueError):
        clamp_window_start(AS_OF, AS_OF, -1)
