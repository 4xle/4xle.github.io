from __future__ import annotations

import dataclasses
import datetime as dt

import numpy as np
import pytest
from change_freshness.layers import reclassify
from change_freshness.summary import SummaryRules, summarise_polygon
from change_freshness.tiers import ConfidenceTier
from conftest import AS_OF, blank, mark

EVERYWHERE = np.ones((8, 8), dtype=bool)


def test_no_change_gives_zero_and_no_dates(rules: SummaryRules) -> None:
    s = summarise_polygon(reclassify(blank()), EVERYWHERE, rules)
    assert (s.n_valid, s.n_changed, s.change_fraction) == (64, 0, 0.0)
    assert s.most_recent_change is None and s.days_since_latest is None


def test_freshness_reports_latest_and_median_age(rules: SummaryRules) -> None:
    raw = blank()
    mark(raw, (0, 0), status=6, day=AS_OF - dt.timedelta(days=10), conf=1200)
    mark(raw, (0, 1), status=6, day=AS_OF - dt.timedelta(days=30), conf=1200)
    mark(raw, (0, 2), status=3, day=AS_OF - dt.timedelta(days=50), conf=500)
    s = summarise_polygon(reclassify(raw), EVERYWHERE, rules)
    assert s.n_changed == 3
    assert s.days_since_latest == 10
    assert s.most_recent_change == AS_OF - dt.timedelta(days=10)
    assert s.median_days_since_change == 30.0
    assert s.changed_by_tier == {"low": 0, "medium": 1, "high": 2}


def test_window_start_is_inclusive_and_one_day_earlier_is_excluded(
    rules: SummaryRules,
) -> None:
    raw = blank()
    mark(raw, (0, 0), status=6, day=rules.window_start, conf=1200)
    mark(
        raw, (5, 5), status=6, day=rules.window_start - dt.timedelta(days=1), conf=1200
    )
    s = summarise_polygon(reclassify(raw), EVERYWHERE, rules)
    assert s.n_changed == 1
    assert s.most_recent_change == rules.window_start


def test_change_after_as_of_is_ignored(rules: SummaryRules) -> None:
    raw = blank()
    mark(raw, (0, 0), status=6, day=AS_OF + dt.timedelta(days=1), conf=1200)
    assert summarise_polygon(reclassify(raw), EVERYWHERE, rules).n_changed == 0


def test_min_tier_filters_the_fraction_but_not_the_tier_breakdown(
    rules: SummaryRules,
) -> None:
    raw = blank()
    mark(raw, (0, 0), status=3, day=AS_OF, conf=50)
    mark(raw, (0, 1), status=6, day=AS_OF, conf=1500)
    strict = dataclasses.replace(rules, min_tier=ConfidenceTier.HIGH)
    s = summarise_polygon(reclassify(raw), EVERYWHERE, strict)
    assert s.n_changed == 1
    assert s.changed_by_tier == {"low": 1, "medium": 0, "high": 1}


def test_nodata_shrinks_the_denominator_and_outside_pixels_are_ignored(
    rules: SummaryRules,
) -> None:
    raw = blank()
    raw.status[:, 4:] = 255
    mark(raw, (0, 0), status=6, day=AS_OF, conf=1200)
    mark(raw, (7, 3), status=6, day=AS_OF, conf=1200)
    polygon = np.zeros((8, 8), dtype=bool)
    polygon[:4, :] = True  # the change at row 7 lies outside
    s = summarise_polygon(reclassify(raw), polygon, rules)
    assert (s.n_valid, s.n_changed) == (16, 1)
    assert s.change_fraction == pytest.approx(1 / 16)


def test_fully_masked_polygon_does_not_divide_by_zero(rules: SummaryRules) -> None:
    raw = blank()
    raw.status[:] = 255
    s = summarise_polygon(reclassify(raw), EVERYWHERE, rules)
    assert (s.n_valid, s.change_fraction) == (0, 0.0)


def test_polygon_must_match_grid(rules: SummaryRules) -> None:
    with pytest.raises(ValueError, match="polygon shape"):
        summarise_polygon(reclassify(blank()), np.ones((3, 3), dtype=bool), rules)


def test_rules_reject_inverted_window(rules: SummaryRules) -> None:
    with pytest.raises(ValueError):
        dataclasses.replace(rules, window_start=AS_OF + dt.timedelta(days=1))
