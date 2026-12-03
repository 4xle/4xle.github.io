import numpy as np
import pytest
from scipy.ndimage import gaussian_filter
from streamseg.edges import GAUSSIAN_TRUNCATE, EdgeBatch, smooth_rows, strip_edges
from streamseg.synthetic import make_raster


def _raster(height: int = 23, width: int = 19) -> np.ndarray:
    return make_raster(height, width, regions=5, noise=0.7, quantum=0.5, seed=3)


def _edges_by_strips(image: np.ndarray, strip_rows: int, sigma: float) -> EdgeBatch:
    parts = [
        strip_edges(image, start, min(start + strip_rows, image.shape[0]), sigma)
        for start in range(0, image.shape[0], strip_rows)
    ]
    return EdgeBatch(
        np.concatenate([p.weight for p in parts]),
        np.concatenate([p.edge_id for p in parts]),
    )


def _expected_edge_count(height: int, width: int) -> int:
    return height * (width - 1) + (height - 1) * width + 2 * (height - 1) * (width - 1)


@pytest.mark.parametrize("sigma", [0.0, 0.8, 1.5])
@pytest.mark.parametrize("strip_rows", [1, 2, 3, 4, 7, 22, 23, 40])
def test_strips_reproduce_the_whole_image_edge_list_exactly(
    strip_rows: int, sigma: float
) -> None:
    image = _raster()
    whole = strip_edges(image, 0, image.shape[0], sigma).sorted(presorted_runs=False)
    streamed = _edges_by_strips(image, strip_rows, sigma).sorted(presorted_runs=False)

    assert len(streamed) == _expected_edge_count(*image.shape)
    assert np.unique(streamed.edge_id).size == len(streamed), (
        "an edge was emitted by two strips"
    )
    np.testing.assert_array_equal(streamed.edge_id, whole.edge_id)
    np.testing.assert_array_equal(
        streamed.weight, whole.weight
    )  # bit-for-bit, not approx


@pytest.mark.parametrize(
    ("row_start", "row_stop"), [(0, 1), (0, 5), (4, 9), (10, 23), (22, 23)]
)
def test_haloed_blur_matches_whole_image_blur_bit_for_bit(
    row_start: int, row_stop: int
) -> None:
    image = _raster()
    whole = gaussian_filter(
        image.astype(np.float64), 1.5, mode="reflect", truncate=GAUSSIAN_TRUNCATE
    )
    np.testing.assert_array_equal(
        smooth_rows(image, row_start, row_stop, 1.5),
        whole[row_start:row_stop].astype(np.float32),
    )


def test_blurring_a_strip_without_halo_corrupts_rows_near_the_seam() -> None:
    # The failure the halo exists to prevent: a strip blurred on its own
    # reflects at its own edge instead of reading the next strip's pixels.
    image = _raster()
    whole = gaussian_filter(
        image.astype(np.float64), 1.5, mode="reflect", truncate=GAUSSIAN_TRUNCATE
    )
    naive = gaussian_filter(
        image[8:16].astype(np.float64), 1.5, mode="reflect", truncate=GAUSSIAN_TRUNCATE
    )
    assert not np.array_equal(naive[0], whole[8])
    assert not np.array_equal(naive[-1], whole[15])
    np.testing.assert_allclose(
        naive[4], whole[12], atol=0.05
    )  # mid-strip is barely affected


def test_degenerate_shapes() -> None:
    row = _raster(1, 9)
    column = _raster(9, 1)
    assert len(strip_edges(row, 0, 1, 0.0)) == 8
    assert len(strip_edges(column, 0, 9, 0.0)) == 8
    assert len(strip_edges(_raster(1, 1), 0, 1, 0.0)) == 0


@pytest.mark.parametrize(("row_start", "row_stop"), [(-1, 3), (3, 3), (5, 2), (0, 24)])
def test_rejects_bad_row_ranges(row_start: int, row_stop: int) -> None:
    with pytest.raises(ValueError, match="bad row range"):
        strip_edges(_raster(), row_start, row_stop, 0.0)


@pytest.mark.parametrize("offset", [0, 1 << 32])
def test_packed_sort_key_and_large_id_fallback_agree_with_lexsort(offset: int) -> None:
    # Below 2**32 the key is packed into one uint64; above it, lexsort is used.
    rng = np.random.default_rng(5)
    weight = rng.integers(0, 4, 2_000).astype(np.float32) / 2
    edge_id = rng.permutation(2_000).astype(np.int64) + offset
    ordered = EdgeBatch(weight, edge_id).sorted(presorted_runs=False)
    order = np.lexsort((edge_id, weight))
    np.testing.assert_array_equal(ordered.weight, weight[order])
    np.testing.assert_array_equal(ordered.edge_id, edge_id[order])
