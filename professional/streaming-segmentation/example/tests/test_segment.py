from pathlib import Path

import numpy as np
import pytest
from streamseg.reference import reference_segment
from streamseg.segment import Params, segment_in_memory, segment_streaming
from streamseg.synthetic import make_raster

PARAMS = Params(scale=6.0, sigma=0.8, min_size=6)


def _stream(
    image: np.ndarray,
    params: Params,
    strip_rows: int,
    workdir: Path,
    batch_rows: int = 97,
):
    workdir.mkdir()
    return segment_streaming(
        image, params, strip_rows=strip_rows, batch_rows=batch_rows, workdir=workdir
    )


@pytest.mark.parametrize("seed", [0, 1, 2])
@pytest.mark.parametrize("sigma", [0.0, 0.8])
def test_in_memory_matches_the_pure_python_oracle(seed: int, sigma: float) -> None:
    image = make_raster(24, 31, regions=6, noise=0.8, quantum=0.5, seed=seed)
    params = Params(scale=6.0, sigma=sigma, min_size=6)
    np.testing.assert_array_equal(
        segment_in_memory(image, params), reference_segment(image, params)
    )


@pytest.mark.parametrize("strip_rows", [1, 2, 3, 5, 8, 36, 37, 50])
def test_streaming_matches_in_memory_for_every_strip_height(
    tmp_path: Path, strip_rows: int
) -> None:
    image = make_raster(37, 41, regions=7, noise=0.9, quantum=0.5, seed=11)
    expected = segment_in_memory(image, PARAMS)
    labels, stats = _stream(image, PARAMS, strip_rows, tmp_path / "work")

    np.testing.assert_array_equal(labels, expected)
    assert stats.strips == -(-37 // strip_rows)
    assert stats.edges == 37 * 40 + 36 * 41 + 2 * 36 * 40


def test_streaming_matches_the_oracle_directly(tmp_path: Path) -> None:
    image = make_raster(20, 26, regions=4, noise=1.0, quantum=1.0, seed=5)
    labels, _ = _stream(
        image, PARAMS, strip_rows=3, workdir=tmp_path / "work", batch_rows=5
    )
    np.testing.assert_array_equal(labels, reference_segment(image, PARAMS))


def test_a_region_straddling_a_seam_stays_one_segment(tmp_path: Path) -> None:
    # Two flat bands split at column 10; strips cut every 4 rows straight through both.
    image = np.zeros((16, 20), np.float32)
    image[:, 10:] = 50.0
    labels, stats = _stream(
        image, Params(scale=1.0, sigma=0.0, min_size=1), 4, tmp_path / "work"
    )
    assert stats.strips == 4
    assert np.unique(labels[:, :10]).size == 1
    assert np.unique(labels[:, 10:]).size == 1
    assert labels[0, 0] != labels[0, 19]


def test_a_boundary_lying_exactly_on_a_seam_is_kept(tmp_path: Path) -> None:
    image = np.zeros((12, 9), np.float32)
    image[6:] = (
        40.0  # boundary between rows 5 and 6; strips of 6 rows put the seam right there
    )
    labels, _ = _stream(
        image, Params(scale=1.0, sigma=0.0, min_size=1), 6, tmp_path / "work"
    )
    assert np.unique(labels).tolist() == [0, 1]
    assert (labels[:6] == 0).all() and (labels[6:] == 1).all()


def test_rejects_a_workdir_that_already_holds_runs(tmp_path: Path) -> None:
    image = make_raster(8, 8, regions=2, noise=0.5, quantum=0.5, seed=0)
    segment_streaming(image, PARAMS, strip_rows=4, batch_rows=10, workdir=tmp_path)
    with pytest.raises(ValueError, match="already holds edge runs"):
        segment_streaming(image, PARAMS, strip_rows=4, batch_rows=10, workdir=tmp_path)


def test_rejects_a_missing_workdir(tmp_path: Path) -> None:
    image = make_raster(8, 8, regions=2, noise=0.5, quantum=0.5, seed=0)
    with pytest.raises(ValueError, match="not a directory"):
        segment_streaming(
            image, PARAMS, strip_rows=4, batch_rows=10, workdir=tmp_path / "nope"
        )


@pytest.mark.parametrize(
    "image",
    [
        np.zeros((4, 4, 3), np.float32),
        np.array([[1.0, np.nan], [0.0, 0.0]], np.float32),
    ],
    ids=["three-band", "nan"],
)
def test_rejects_unsupported_rasters(image: np.ndarray) -> None:
    with pytest.raises(ValueError):
        segment_in_memory(image, PARAMS)


def test_streaming_validates_per_strip_not_whole_raster(tmp_path: Path) -> None:
    """A NaN in the last strip is caught, and only when that strip is reached."""
    image = make_raster(16, 8, regions=2, noise=0.5, quantum=0.5, seed=0)
    image[15, 3] = np.nan
    with pytest.raises(ValueError, match="NaN or infinite"):
        segment_streaming(image, PARAMS, strip_rows=4, batch_rows=10, workdir=tmp_path)
    # Strips before the bad one were already spilled, which proves nothing
    # scanned the whole raster up front.
    assert any(tmp_path.glob("run-*.parquet"))


@pytest.mark.parametrize(
    "kwargs",
    [
        dict(scale=0, sigma=0.5, min_size=1),
        dict(scale=1, sigma=-1, min_size=1),
        dict(scale=1, sigma=0, min_size=0),
    ],
)
def test_rejects_invalid_parameters(kwargs: dict) -> None:
    with pytest.raises(ValueError, match="invalid parameters"):
        Params(**kwargs)
