from __future__ import annotations

import datetime as dt

import numpy as np
import pytest
from change_freshness.composite import Vintage, composite_vintages
from change_freshness.summary import SummaryRules, summarise_polygon
from change_freshness.synthetic import Scene, SceneSpec, make_scene, rasterise_polygon
from conftest import AS_OF, blank, mark

EVERYWHERE = np.ones((8, 8), dtype=bool)


def test_most_recent_confirmed_change_wins_regardless_of_input_order() -> None:
    old, new = blank(), blank()
    mark(old, (0, 0), status=6, day=dt.date(2024, 5, 1), conf=1500)
    mark(old, (1, 1), status=3, day=dt.date(2024, 5, 1), conf=450)
    mark(new, (0, 0), status=3, day=dt.date(2025, 8, 1), conf=420)
    merged = composite_vintages(
        [Vintage(2025, new), Vintage(2024, old)], EVERYWHERE
    ).change
    assert merged.change_date[0, 0] == np.datetime64("2025-08-01")
    assert merged.confidence[0, 0] == 420
    assert merged.change_date[1, 1] == np.datetime64("2024-05-01")
    assert merged.confirmed.sum() == 2


def test_per_year_fractions_share_one_denominator() -> None:
    y1, y2 = blank(), blank()
    mark(y1, (0, slice(0, 4)), status=6, day=dt.date(2024, 5, 1), conf=1500)
    mark(y2, (0, slice(2, 6)), status=6, day=dt.date(2025, 5, 1), conf=1500)
    result = composite_vintages([Vintage(2024, y1), Vintage(2025, y2)], EVERYWHERE)
    assert result.fraction_by_year == {2024: 4 / 64, 2025: 4 / 64}
    assert result.change.confirmed.sum() == 6  # union is smaller than the sum


def test_missing_and_mismatched_vintages_are_skipped_with_a_reason() -> None:
    result = composite_vintages(
        [Vintage(2024, blank()), Vintage(2025, blank((4, 4))), Vintage(2026, None)],
        EVERYWHERE,
    )
    assert set(result.skipped) == {2025, 2026}
    assert "grid mismatch" in result.skipped[2025]
    assert result.skipped[2026] == "not available"
    assert list(result.fraction_by_year) == [2024]


def test_no_usable_vintage_is_an_error() -> None:
    with pytest.raises(ValueError, match="no usable vintages"):
        composite_vintages([Vintage(2026, None)], EVERYWHERE)


def test_rasterise_square() -> None:
    mask = rasterise_polygon([(1.0, 1.0), (4.0, 1.0), (4.0, 4.0), (1.0, 4.0)], (6, 6))
    assert mask.sum() == 9
    assert mask[1:4, 1:4].all()


@pytest.mark.parametrize("scene", list(Scene))
def test_synthetic_scenes_end_to_end(scene: Scene, rules: SummaryRules) -> None:
    shape = (64, 64)
    polygon = rasterise_polygon(
        [(4.0, 4.0), (58.0, 6.0), (60.0, 58.0), (8.0, 54.0)], shape
    )
    raw = make_scene(scene, SceneSpec(shape, AS_OF, seed=7))
    change = composite_vintages([Vintage(2026, raw)], polygon).change
    summary = summarise_polygon(change, polygon, rules)
    if scene is Scene.QUIET:
        assert summary.change_fraction == 0.0  # unconfirmed noise never counts
    else:
        assert 0.05 < summary.change_fraction < 0.3
