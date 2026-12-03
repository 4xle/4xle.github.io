"""Majority (mode) filter for label rasters, compiled with Numba.

Segment ids are names, not quantities. A median filter sorts the ids in a
window and picks the middle one, so at a junction of three segments it can
choose a label that holds a single pixel of the window simply because its id
is numerically in between. The mode picks the label that actually dominates
the neighbourhood.

Ties: the centre pixel keeps its label if it is among the most frequent;
otherwise the smallest tied id wins. Borders use nearest-pixel padding.
"""

import numpy as np
from numba import njit, prange


def mode_filter(labels: np.ndarray, radius: int) -> np.ndarray:
    """Return the (2*radius+1)^2 mode filter of a 2-D integer label raster."""
    if labels.ndim != 2:
        raise ValueError(f"expected a 2-D label raster, got shape {labels.shape}")
    if not np.issubdtype(labels.dtype, np.integer):
        raise TypeError(f"labels must be integers, got {labels.dtype}")
    if radius < 1:
        raise ValueError(f"radius must be >= 1, got {radius}")
    out = np.empty_like(labels)
    _mode_filter(labels, radius, out)
    return out


@njit(parallel=True, cache=True)
def _mode_filter(labels: np.ndarray, radius: int, out: np.ndarray) -> None:
    height, width = labels.shape
    span = 2 * radius + 1
    for y in prange(height):
        window = np.empty(span * span, dtype=labels.dtype)
        for x in range(width):
            centre = labels[y, x]
            n = 0
            uniform = True
            for dy in range(-radius, radius + 1):
                yy = min(max(y + dy, 0), height - 1)
                for dx in range(-radius, radius + 1):
                    xx = min(max(x + dx, 0), width - 1)
                    window[n] = labels[yy, xx]
                    uniform = uniform and window[n] == centre
                    n += 1
            # Most pixels sit inside a segment: nothing to vote on, skip the sort.
            out[y, x] = centre if uniform else _majority(window, centre)


@njit(cache=True)
def _majority(window: np.ndarray, centre: int) -> int:
    window.sort()
    best = window[0]
    best_count = 0
    centre_count = 0
    run_start = 0
    for i in range(1, window.shape[0] + 1):
        if i == window.shape[0] or window[i] != window[run_start]:
            count = i - run_start
            value = window[run_start]
            if count > best_count:
                best, best_count = value, count
            if value == centre:
                centre_count = count
            run_start = i
    return centre if centre_count == best_count else best
