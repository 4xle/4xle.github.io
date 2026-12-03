from __future__ import annotations

import numpy as np
import pytest
from disturbance_etl import NODATA
from disturbance_etl.grid import (
    GridSpec,
    NoOverlap,
    align_to,
    mean_downsample,
    mode_downsample,
    to_resolution,
)

N = NODATA


def u8(rows: list[list[int]]) -> np.ndarray:
    return np.array(rows, dtype=np.uint8)


class TestModeDownsample:
    def test_majority_wins(self) -> None:
        assert mode_downsample(u8([[6, 6], [6, 0]]), 2).tolist() == [[6]]

    def test_tie_goes_to_lowest_code(self) -> None:
        assert mode_downsample(u8([[6, 6], [0, 0]]), 2).tolist() == [[0]]

    def test_nodata_is_ignored_when_any_valid(self) -> None:
        assert mode_downsample(u8([[N, N], [N, 3]]), 2).tolist() == [[3]]

    def test_all_nodata_stays_nodata(self) -> None:
        assert mode_downsample(u8([[N, N], [N, N]]), 2).tolist() == [[N]]

    def test_never_invents_codes_where_mean_does(self) -> None:
        block = u8([[6, 6, 0, 0], [6, 0, 6, 0]])
        assert mean_downsample(block, 2).tolist() == [[4, 2]]
        assert mode_downsample(block, 2).tolist() == [[6, 0]]
        rng = np.random.default_rng(0)
        data = rng.choice(np.array([0, 3, 6, N], dtype=np.uint8), size=(32, 32))
        assert set(np.unique(mode_downsample(data, 4))) <= {0, 3, 6, N}

    def test_rejects_indivisible_shape(self) -> None:
        with pytest.raises(ValueError, match="not divisible"):
            mode_downsample(np.zeros((3, 4), dtype=np.uint8), 2)


class TestToResolution:
    def test_upsample_repeats(self) -> None:
        assert to_resolution(u8([[1, 2]]), 30, 15).tolist() == [
            [1, 1, 2, 2],
            [1, 1, 2, 2],
        ]

    def test_downsample_uses_mode(self) -> None:
        assert to_resolution(u8([[6, 6], [6, 0]]), 15, 30).tolist() == [[6]]

    @pytest.mark.parametrize(("src", "dst"), [(30, 20), (20, 30)])
    def test_non_integer_ratio_raises(self, src: int, dst: int) -> None:
        with pytest.raises(ValueError, match="not a multiple"):
            to_resolution(np.zeros((6, 6), dtype=np.uint8), src, dst)


REF = GridSpec(left=0, top=120, res=30, width=4, height=4)


class TestAlignTo:
    def test_identity(self) -> None:
        data = np.arange(16, dtype=np.uint8).reshape(4, 4)
        assert np.array_equal(align_to(data, REF, REF), data)

    def test_partial_overlap_fills_rest_with_nodata(self) -> None:
        src = GridSpec(left=60, top=60, res=30, width=4, height=4)
        out = align_to(np.full((4, 4), 5, dtype=np.uint8), src, REF)
        assert out[2:, 2:].tolist() == [[5, 5], [5, 5]]
        assert (out[:2, :] == N).all()
        assert (out[:, :2] == N).all()

    def test_finer_granule_is_mode_resampled_onto_reference(self) -> None:
        src = GridSpec(left=0, top=120, res=15, width=8, height=8)
        fine = np.zeros((8, 8), dtype=np.uint8)
        fine[:2, :2] = [[6, 6], [6, 0]]
        out = align_to(fine, src, REF)
        assert out[0, 0] == 6
        assert out.shape == REF.shape

    def test_no_overlap_raises(self) -> None:
        src = GridSpec(
            left=120, top=120, res=30, width=2, height=2
        )  # touches edge only
        with pytest.raises(NoOverlap):
            align_to(np.zeros((2, 2), dtype=np.uint8), src, REF)

    def test_shape_mismatch_raises(self) -> None:
        with pytest.raises(ValueError, match="does not match its grid"):
            align_to(np.zeros((3, 4), dtype=np.uint8), REF, REF)

    def test_off_lattice_origin_raises(self) -> None:
        src = GridSpec(left=10, top=120, res=30, width=4, height=4)
        with pytest.raises(ValueError, match="lattice"):
            align_to(np.zeros((4, 4), dtype=np.uint8), src, REF)

    def test_non_whole_extent_raises(self) -> None:
        src = GridSpec(left=0, top=120, res=15, width=3, height=4)
        with pytest.raises(ValueError, match="whole number"):
            align_to(np.zeros((4, 3), dtype=np.uint8), src, REF)


def test_intersects_is_strict_and_pad_widens() -> None:
    edge = GridSpec(left=120, top=120, res=30, width=2, height=2)
    assert not REF.intersects(edge)
    assert REF.intersects(edge, pad=1)


def test_degenerate_grid_rejected() -> None:
    with pytest.raises(ValueError, match="degenerate"):
        GridSpec(0, 0, 30, 0, 4)
