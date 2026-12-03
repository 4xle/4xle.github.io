"""The forest-only twin: multiply the composite by a 0/1 forest mask, block by block.

Forest classes are the public NLCD land-cover codes for deciduous (41),
evergreen (42) and mixed (43) forest and woody wetlands (90).

Note the semantics of a multiply: every non-forest pixel becomes 0 ("no
disturbance"), including pixels that were no-data. No-data survives only
inside forest. That matches the behaviour being re-told; whether a reader
should see "0" or "not forest" there is a fair question (see the README).
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

from disturbance_etl.composite import iter_windows

FOREST_CLASSES = (41, 42, 43, 90)


def forest_mask(landcover: NDArray[np.uint8]) -> NDArray[np.uint8]:
    return np.isin(landcover, FOREST_CLASSES).astype(np.uint8)


def multiply_blockwise(
    status: NDArray[np.uint8], mask: NDArray[np.uint8], block: int
) -> NDArray[np.uint8]:
    if status.shape != mask.shape:
        raise ValueError(f"grid mismatch: status {status.shape} vs mask {mask.shape}")
    out = np.empty_like(status)
    for rows, cols in iter_windows(status.shape, block):
        out[rows, cols] = status[rows, cols] * mask[rows, cols]
    return out
