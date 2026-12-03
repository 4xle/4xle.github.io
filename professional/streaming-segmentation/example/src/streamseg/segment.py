"""Public entry points: whole-image and strip-streaming Felzenszwalb segmentation."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np
from streamseg.edges import strip_edges
from streamseg.spill import merge_runs, write_run
from streamseg.unionfind import UnionFind


@dataclass(frozen=True)
class Params:
    """Felzenszwalb parameters.

    ``scale`` (k) biases towards larger segments; ``sigma`` is the pre-blur;
    ``min_size`` is the smallest segment the clean-up pass will leave alone.
    """

    scale: float
    sigma: float
    min_size: int

    def __post_init__(self) -> None:
        if self.scale <= 0 or self.sigma < 0 or self.min_size < 1:
            raise ValueError(f"invalid parameters: {self}")


@dataclass(frozen=True)
class StreamingStats:
    strips: int
    edges: int
    spilled_bytes: int
    merge_batches: int


def segment_in_memory(image: np.ndarray, params: Params) -> np.ndarray:
    """Segment with every edge held and sorted in RAM. The baseline."""
    _check_image(image)
    height, width = image.shape
    edges = strip_edges(image, 0, height, params.sigma).sorted(presorted_runs=False)
    state = UnionFind.for_raster(height, width)
    state.merge_batch(edges.weight, edges.edge_id, params.scale)
    state.absorb_small_batch(edges.edge_id, params.min_size)
    return state.labels(height)


def segment_streaming(
    image: np.ndarray,
    params: Params,
    *,
    strip_rows: int,
    batch_rows: int,
    workdir: Path,
) -> tuple[np.ndarray, StreamingStats]:
    """Segment strip by strip, spilling edges to Parquet in ``workdir``.

    ``image`` may be a ``np.memmap``: each strip reads ``strip_rows`` plus a
    small halo of rows, and validates only those rows. The caller owns ``workdir`` and its cleanup.
    """
    _check_image(image)
    if strip_rows < 1 or batch_rows < 1:
        raise ValueError(
            f"strip_rows and batch_rows must be positive, got {strip_rows}, {batch_rows}"
        )
    if not workdir.is_dir():
        raise ValueError(f"workdir {workdir} is not a directory")
    if any(workdir.glob("run-*.parquet")):
        raise ValueError(
            f"workdir {workdir} already holds edge runs; refusing to mix jobs"
        )

    height, width = image.shape
    runs: list[Path] = []
    edges_total = 0
    spilled = 0
    for strip_index, row_start in enumerate(range(0, height, strip_rows)):
        edges = strip_edges(
            image, row_start, min(row_start + strip_rows, height), params.sigma
        )
        if len(edges) == 0:
            continue
        path = workdir / f"run-{strip_index:05d}.parquet"
        spilled += write_run(path, edges)
        edges_total += len(edges)
        runs.append(path)

    state = UnionFind.for_raster(height, width)
    batches = 0
    for batch in merge_runs(runs, batch_rows):
        state.merge_batch(batch.weight, batch.edge_id, params.scale)
        batches += 1
    # The clean-up pass needs the same global order, so the runs are merged again
    # rather than kept: re-reading disk is cheaper than holding every edge.
    for batch in merge_runs(runs, batch_rows):
        state.absorb_small_batch(batch.edge_id, params.min_size)

    stats = StreamingStats(
        strips=len(runs),
        edges=edges_total,
        spilled_bytes=spilled,
        merge_batches=batches,
    )
    return state.labels(height), stats


def _check_image(image: np.ndarray) -> None:
    # Finiteness is checked per strip in ``smooth_rows``, on the rows it reads,
    # so a memmapped raster is never scanned or copied whole.
    if image.ndim != 2:
        raise ValueError(f"expected a single-band 2-D raster, got shape {image.shape}")
