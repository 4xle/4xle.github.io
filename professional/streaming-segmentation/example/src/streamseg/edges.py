"""Edge construction for an 8-connected pixel graph, one band of rows at a time.

Every undirected edge is stored once, from its upper/left endpoint, and is
identified by ``edge_id = pixel * 4 + direction``. That id is

* unique, so it is a total-order tie-breaker for equal weights, and
* independent of how the raster was cut into strips,

which is what lets a strip-wise build reproduce the whole-image edge list
exactly. ``dst`` is never stored: it is decoded from the id and the width.

Seam rule: a strip ``[row_start, row_stop)`` owns every edge whose *source*
pixel lies in those rows. Edges pointing down out of the last row need one
row of look-ahead from the next strip, so each strip reads ``row_stop + 1``.
Smoothing needs more context than that; see ``smooth_rows``.
"""

from dataclasses import dataclass

import numpy as np
from scipy.ndimage import gaussian_filter

# (dy, dx) for direction codes 0..3: right, down, down-right, down-left.
DIRECTIONS: tuple[tuple[int, int], ...] = ((0, 1), (1, 0), (1, 1), (1, -1))
GAUSSIAN_TRUNCATE = 4.0


@dataclass(frozen=True)
class EdgeBatch:
    """Edges as two parallel columns. ``weight`` is float32, ``edge_id`` int64."""

    weight: np.ndarray
    edge_id: np.ndarray

    def __len__(self) -> int:
        return int(self.weight.shape[0])

    def sorted(self, *, presorted_runs: bool) -> "EdgeBatch":
        """Return a copy ordered by (weight, edge_id): the global merge order.

        Keys are unique (edge ids are), so stability never changes the result;
        ``presorted_runs`` only picks the faster algorithm. Pass True when the
        batch is a concatenation of already-sorted runs, as the k-way merge's is.
        """
        if self.edge_id.size and int(self.edge_id.max()) >= 1 << 32:
            # Over a gigapixel the id no longer fits in 32 bits: use two keys.
            order = np.lexsort((self.edge_id, self.weight))
        else:
            # Non-negative floats' IEEE bit patterns sort like their values,
            # so (weight, edge_id) packs into a single uint64 key.
            bits = self.weight.view(np.uint32).astype(np.uint64)
            key = (bits << np.uint64(32)) | self.edge_id.astype(np.uint64)
            # Timsort ("stable") detects and merges existing runs; quicksort
            # is faster on unordered input.
            order = np.argsort(key, kind="stable" if presorted_runs else "quicksort")
        return EdgeBatch(self.weight[order], self.edge_id[order])


def gaussian_radius(sigma: float) -> int:
    """Rows of context either side that ``gaussian_filter`` reads for one row."""
    return int(GAUSSIAN_TRUNCATE * sigma + 0.5)


def _finite_rows(rows: np.ndarray) -> np.ndarray:
    """Validate only the rows about to be used, so a memmap is never read whole."""
    if not np.isfinite(rows).all():
        raise ValueError("raster contains NaN or infinite values; fill nodata first")
    return rows


def smooth_rows(
    image: np.ndarray, row_start: int, row_stop: int, sigma: float
) -> np.ndarray:
    """Rows ``[row_start, row_stop)`` of the *whole-image* Gaussian blur.

    Blurring a strip on its own is wrong near its top and bottom: the filter
    would reflect at the strip edge instead of reading the real neighbours.
    Reading a halo of ``gaussian_radius(sigma)`` extra rows each side and
    cropping it off afterwards gives bit-for-bit the same rows as blurring the
    full raster, because every output row then sees identical inputs.
    """
    if sigma == 0:
        return _finite_rows(image[row_start:row_stop]).astype(np.float32)
    halo = gaussian_radius(sigma)
    lo = max(0, row_start - halo)
    hi = min(image.shape[0], row_stop + halo)
    window = gaussian_filter(
        _finite_rows(image[lo:hi]).astype(np.float64),
        sigma=sigma,
        mode="reflect",
        truncate=GAUSSIAN_TRUNCATE,
    )
    return window[row_start - lo : row_stop - lo].astype(np.float32)


def strip_edges(
    image: np.ndarray, row_start: int, row_stop: int, sigma: float
) -> EdgeBatch:
    """All edges whose source pixel lies in rows ``[row_start, row_stop)``."""
    height, width = image.shape
    if not 0 <= row_start < row_stop <= height:
        raise ValueError(f"bad row range [{row_start}, {row_stop}) for height {height}")

    rows = smooth_rows(image, row_start, min(row_stop + 1, height), sigma)
    owned = row_stop - row_start
    # Rows that have a row below them (the last image row has none).
    with_below = min(owned, rows.shape[0] - 1)

    weights: list[np.ndarray] = []
    ids: list[np.ndarray] = []
    for direction, (dy, dx) in enumerate(DIRECTIONS):
        n_rows = owned if dy == 0 else with_below
        x_lo = max(0, -dx)
        x_hi = width - max(0, dx)
        if n_rows == 0 or x_hi <= x_lo:
            continue
        src = rows[:n_rows, x_lo:x_hi]
        dst = rows[dy : dy + n_rows, x_lo + dx : x_hi + dx]
        weights.append(np.abs(src - dst).ravel())

        ys = np.arange(row_start, row_start + n_rows, dtype=np.int64)[:, None]
        xs = np.arange(x_lo, x_hi, dtype=np.int64)[None, :]
        ids.append(((ys * width + xs) * 4 + direction).ravel())

    if not weights:
        return EdgeBatch(np.empty(0, np.float32), np.empty(0, np.int64))
    return EdgeBatch(np.concatenate(weights), np.concatenate(ids))
