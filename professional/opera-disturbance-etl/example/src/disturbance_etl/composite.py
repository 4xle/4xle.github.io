"""Collapse a stack of per-pass status bands into one monthly band.

Status codes follow the public OPERA DIST-ALERT VEG-DIST-STATUS layer:
0 no disturbance; 1/2/3 first, provisional and confirmed detection below
50 % vegetation-cover loss; 4/5/6 the same stages at or above 50 %;
7/8 confirmed and finished; 255 no data.

Rule per pixel, in priority order:

1. any pass says 6 (confirmed, >= 50 % loss)  -> 6
2. else any pass says 3 (confirmed, < 50 % loss) -> 3
3. else the highest valid code seen this month
4. every pass was no-data -> no-data

The work is done one block at a time, so peak memory is bounded by
``n_passes x block x block`` rather than the whole stack.
"""

from __future__ import annotations

from collections.abc import Iterator

import numpy as np
from numpy.typing import NDArray

from disturbance_etl import NODATA

CONFIRMED_MAJOR = 6
CONFIRMED_MINOR = 3


def composite_pixels(
    stack: NDArray[np.uint8], nodata: int = NODATA
) -> NDArray[np.uint8]:
    """Apply the priority rule to a ``(passes, rows, cols)`` array."""
    if stack.ndim != 3:
        raise ValueError(f"expected (passes, rows, cols), got {stack.shape}")
    valid = stack != nodata
    out = np.where(valid, stack, 0).max(axis=0).astype(np.uint8)
    out[~valid.any(axis=0)] = nodata
    out[(stack == CONFIRMED_MINOR).any(axis=0)] = CONFIRMED_MINOR
    out[(stack == CONFIRMED_MAJOR).any(axis=0)] = CONFIRMED_MAJOR
    return out


def iter_windows(shape: tuple[int, int], block: int) -> Iterator[tuple[slice, slice]]:
    """Row-major block windows covering ``shape``; edge blocks may be smaller."""
    if block < 1:
        raise ValueError(f"block must be >= 1, got {block}")
    rows, cols = shape
    for r in range(0, rows, block):
        for c in range(0, cols, block):
            yield slice(r, min(r + block, rows)), slice(c, min(c + block, cols))


def composite_windowed(
    stack: NDArray[np.uint8], block: int, nodata: int = NODATA
) -> NDArray[np.uint8]:
    """Same answer as ``composite_pixels`` but only ever reads one block of the stack."""
    out = np.full(stack.shape[1:], nodata, dtype=np.uint8)
    for rows, cols in iter_windows(out.shape, block):
        out[rows, cols] = composite_pixels(np.asarray(stack[:, rows, cols]), nodata)
    return out
