import numpy as np
import pytest
from scipy.ndimage import generic_filter, median_filter
from streamseg.modefilter import mode_filter


def _oracle(labels: np.ndarray, radius: int) -> np.ndarray:
    def majority(window: np.ndarray) -> float:
        centre = window[window.size // 2]
        values, counts = np.unique(window, return_counts=True)
        top = counts.max()
        if counts[values == centre][0] == top:
            return centre
        return values[counts == top].min()

    return generic_filter(labels, majority, size=2 * radius + 1, mode="nearest").astype(
        labels.dtype
    )


@pytest.mark.parametrize("radius", [1, 2])
def test_matches_a_slow_but_obvious_oracle(radius: int) -> None:
    rng = np.random.default_rng(1)
    labels = rng.integers(0, 4, size=(17, 23)).astype(np.int32)
    np.testing.assert_array_equal(mode_filter(labels, radius), _oracle(labels, radius))


def test_median_picks_a_minority_label_at_a_junction_and_mode_does_not() -> None:
    # A 3x3 window at a three-way junction: four 1s, one 5, four 9s.
    window = np.array([[1, 1, 9], [1, 5, 9], [1, 9, 9]], np.int32)
    assert (
        median_filter(window, size=3, mode="nearest")[1, 1] == 5
    )  # the single stray pixel wins
    assert mode_filter(window, 1)[1, 1] in (1, 9)


def test_removes_an_isolated_pixel_and_keeps_straight_boundaries() -> None:
    labels = np.zeros((9, 9), np.int32)
    labels[:, 5:] = 3
    labels[2, 2] = 7
    smoothed = mode_filter(labels, 1)
    assert smoothed[2, 2] == 0
    np.testing.assert_array_equal(smoothed[:, :5], 0)
    np.testing.assert_array_equal(smoothed[:, 5:], 3)


def test_rejects_float_labels_and_bad_radius() -> None:
    with pytest.raises(TypeError):
        mode_filter(np.zeros((3, 3), np.float32), 1)
    with pytest.raises(ValueError):
        mode_filter(np.zeros((3, 3), np.int32), 0)
    with pytest.raises(ValueError):
        mode_filter(np.zeros(9, np.int32), 1)
