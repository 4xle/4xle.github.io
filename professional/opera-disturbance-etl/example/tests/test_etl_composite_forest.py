from __future__ import annotations

import numpy as np
import pytest
from disturbance_etl import NODATA
from disturbance_etl.composite import composite_pixels, composite_windowed, iter_windows
from disturbance_etl.forest import forest_mask, multiply_blockwise

N = NODATA


def one_pixel(*passes: int) -> int:
    stack = np.array(passes, dtype=np.uint8).reshape(len(passes), 1, 1)
    return int(composite_pixels(stack)[0, 0])


@pytest.mark.parametrize(
    ("passes", "expected", "why"),
    [
        ((4, 5, 6, 8), 6, "6 beats a later, higher 8"),
        ((1, 2, 3, 5), 3, "3 beats a higher 5"),
        ((3, 7, 8), 3, "3 beats 7 and 8"),
        ((3, 6), 6, "6 beats 3"),
        ((1, 4, 2), 4, "otherwise the highest valid code"),
        ((0, N, 1), 1, "no-data does not win the max"),
        ((0, N), 0, "0 plus no-data is 0"),
        ((N, N, N), N, "all no-data stays no-data"),
        ((7,), 7, "a lone 7 survives as the max"),
    ],
)
def test_priority_rule(passes: tuple[int, ...], expected: int, why: str) -> None:
    assert one_pixel(*passes) == expected, why


def test_rejects_2d_input() -> None:
    with pytest.raises(ValueError, match="passes, rows, cols"):
        composite_pixels(np.zeros((4, 4), dtype=np.uint8))


@pytest.mark.parametrize("block", [1, 3, 7, 16, 64])
def test_windowed_equals_whole(block: int) -> None:
    rng = np.random.default_rng(42)
    codes = np.array([0, 1, 2, 3, 4, 5, 6, 7, 8, N], dtype=np.uint8)
    stack = rng.choice(codes, size=(5, 37, 23))
    assert np.array_equal(composite_windowed(stack, block), composite_pixels(stack))


def test_windows_cover_shape_exactly_once() -> None:
    seen = np.zeros((10, 7), dtype=int)
    for rows, cols in iter_windows(seen.shape, 4):
        seen[rows, cols] += 1
    assert (seen == 1).all()


def test_zero_block_rejected() -> None:
    with pytest.raises(ValueError, match="block"):
        list(iter_windows((4, 4), 0))


def test_forest_mask_classes() -> None:
    lc = np.array([[41, 42, 43, 90, 81, 21, 11, 95]], dtype=np.uint8)
    assert forest_mask(lc).tolist() == [[1, 1, 1, 1, 0, 0, 0, 0]]


def test_multiply_zeroes_non_forest_including_nodata() -> None:
    status = np.array([[6, N, 3, N]], dtype=np.uint8)
    mask = np.array([[1, 1, 0, 0]], dtype=np.uint8)
    assert multiply_blockwise(status, mask, block=1).tolist() == [[6, N, 0, 0]]


def test_multiply_rejects_grid_mismatch() -> None:
    with pytest.raises(ValueError, match="grid mismatch"):
        multiply_blockwise(
            np.zeros((4, 4), dtype=np.uint8), np.zeros((4, 5), dtype=np.uint8), 2
        )
