import numpy as np
import pytest
from conftest import SMALL_GRID, constant_raster

from monthly_index.raster import NODATA
from monthly_index.zonal import Parcel, Polygon, parcel_mask, zonal_stats

# SMALL_GRID: 10x10 pixels of 10 m, top-left corner at (0, 100).


def square(
    x0: float, y0: float, x1: float, y1: float
) -> tuple[tuple[float, float], ...]:
    return ((x0, y0), (x1, y0), (x1, y1), (x0, y1))


def test_mask_selects_pixels_whose_centres_are_inside() -> None:
    parcel = Parcel("p", (Polygon(square(0, 60, 40, 100)),))
    mask = parcel_mask(parcel, SMALL_GRID)
    assert mask.sum() == 16
    assert mask[:4, :4].all()


def test_hole_is_excluded() -> None:
    parcel = Parcel(
        "p", (Polygon(square(0, 0, 100, 100), holes=(square(20, 20, 40, 40),)),)
    )
    assert parcel_mask(parcel, SMALL_GRID).sum() == 100 - 4


def test_overlapping_parts_are_counted_once() -> None:
    a = Polygon(square(0, 60, 40, 100))
    b = Polygon(square(20, 40, 60, 80))  # overlaps a by 2x2 pixels
    assert parcel_mask(Parcel("p", (a, b)), SMALL_GRID).sum() == 16 + 16 - 4


def test_triangle_matches_expected_pixel_count() -> None:
    triangle = ((0.0, 0.0), (100.0, 0.0), (0.0, 100.0))
    # Centres strictly below the diagonal x + y = 100: 45 of the 100 pixels.
    assert parcel_mask(Parcel("p", (Polygon(triangle),)), SMALL_GRID).sum() == 45


def test_nodata_is_masked_but_zero_is_kept() -> None:
    raster = constant_raster(0.8)
    raster.values[0, 0] = NODATA
    raster.values[0, 1] = 0.0
    mask = np.zeros_like(raster.values, dtype=bool)
    mask[0, :4] = True
    stats = zonal_stats(raster, mask)
    assert stats.covered_pixels == 4
    assert stats.valid_pixels == 3
    assert stats.mean == pytest.approx((0.0 + 0.8 + 0.8) / 3)


def test_parcel_outside_raster_has_no_data() -> None:
    parcel = Parcel("far", (Polygon(square(5000, 5000, 5100, 5100)),))
    stats = zonal_stats(constant_raster(0.5), parcel_mask(parcel, SMALL_GRID))
    assert stats.valid_pixels == 0
    assert stats.mean is None


def test_fully_clouded_parcel_has_no_data() -> None:
    raster = constant_raster(NODATA)
    stats = zonal_stats(raster, np.ones_like(raster.values, dtype=bool))
    assert stats.covered_pixels == 100
    assert stats.valid_pixels == 0
