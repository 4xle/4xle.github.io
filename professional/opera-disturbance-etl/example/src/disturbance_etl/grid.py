"""Pixel grids and categorical-safe alignment onto a reference grid.

Real granules arrive in different projections and extents and need a full
reprojection. Here a grid is an axis-aligned lattice in one shared integer
coordinate space, so "reprojection" reduces to a change of resolution plus
an integer offset. That keeps the example dependency-free while preserving
the two things that matter: resampling must not invent categories, and a
granule that does not actually overlap the cell must not abort the cell.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from disturbance_etl import NODATA


class NoOverlap(Exception):
    """The granule's footprint does not intersect the reference grid."""


@dataclass(frozen=True)
class GridSpec:
    """A north-up lattice: top-left corner, square pixel size, and shape."""

    left: int
    top: int
    res: int
    width: int
    height: int

    def __post_init__(self) -> None:
        if self.res <= 0 or self.width <= 0 or self.height <= 0:
            raise ValueError(f"degenerate grid: {self}")

    @property
    def right(self) -> int:
        return self.left + self.width * self.res

    @property
    def bottom(self) -> int:
        return self.top - self.height * self.res

    @property
    def shape(self) -> tuple[int, int]:
        return (self.height, self.width)

    def intersects(self, other: GridSpec, pad: int = 0) -> bool:
        return (
            self.left - pad < other.right
            and other.left < self.right + pad
            and self.bottom - pad < other.top
            and other.bottom < self.top + pad
        )


def mode_downsample(
    data: NDArray[np.uint8], factor: int, nodata: int = NODATA
) -> NDArray[np.uint8]:
    """Coarsen by ``factor`` taking the most common valid code in each block.

    No-data is ignored unless a block is entirely no-data. Ties go to the
    lowest code, which is a choice of this example, not a property of mode
    resampling in general.
    """
    h, w = data.shape
    if factor < 1 or h % factor or w % factor:
        raise ValueError(f"shape {data.shape} is not divisible by factor {factor}")
    blocks = (
        data.reshape(h // factor, factor, w // factor, factor)
        .swapaxes(1, 2)
        .reshape(h // factor, w // factor, factor * factor)
    )
    best = np.full((h // factor, w // factor), nodata, dtype=np.uint8)
    best_count = np.zeros(best.shape, dtype=np.int64)
    for code in np.unique(
        blocks
    ):  # ascending, so a strict ">" keeps the lowest on ties
        if code == nodata:
            continue
        count = (blocks == code).sum(axis=-1)
        wins = count > best_count
        best[wins] = code
        best_count[wins] = count[wins]
    return best


def mean_downsample(
    data: NDArray[np.uint8], factor: int, nodata: int = NODATA
) -> NDArray[np.uint8]:
    """The wrong tool, kept for contrast: averaging codes invents new codes."""
    h, w = data.shape
    blocks = data.reshape(h // factor, factor, w // factor, factor).astype(float)
    blocks[blocks == nodata] = np.nan
    with np.errstate(invalid="ignore"):
        mean = np.nanmean(blocks, axis=(1, 3))
    return np.where(np.isnan(mean), nodata, np.rint(mean)).astype(np.uint8)


def to_resolution(
    data: NDArray[np.uint8], src_res: int, dst_res: int, nodata: int = NODATA
) -> NDArray[np.uint8]:
    """Resample categorical codes between integer-related resolutions."""
    if src_res == dst_res:
        return data
    if src_res > dst_res:
        if src_res % dst_res:
            raise ValueError(f"{src_res} is not a multiple of {dst_res}")
        factor = src_res // dst_res
        return np.repeat(np.repeat(data, factor, axis=0), factor, axis=1)
    if dst_res % src_res:
        raise ValueError(f"{dst_res} is not a multiple of {src_res}")
    return mode_downsample(data, dst_res // src_res, nodata)


def align_to(
    data: NDArray[np.uint8], src: GridSpec, ref: GridSpec, nodata: int = NODATA
) -> NDArray[np.uint8]:
    """Return ``data`` resampled and placed on ``ref``; uncovered pixels are no-data.

    Raises ``NoOverlap`` when the footprints do not intersect, and
    ``ValueError`` for malformed input (wrong shape, off the reference lattice).
    """
    if data.shape != src.shape:
        raise ValueError(f"data shape {data.shape} does not match its grid {src.shape}")
    if (src.left - ref.left) % ref.res or (src.top - ref.top) % ref.res:
        raise ValueError("granule origin is not on the reference pixel lattice")
    if (src.width * src.res) % ref.res or (src.height * src.res) % ref.res:
        raise ValueError("granule extent is not a whole number of reference pixels")

    resampled = to_resolution(data, src.res, ref.res, nodata)
    on_ref_res = GridSpec(
        src.left, src.top, ref.res, resampled.shape[1], resampled.shape[0]
    )

    left, right = max(on_ref_res.left, ref.left), min(on_ref_res.right, ref.right)
    top, bottom = min(on_ref_res.top, ref.top), max(on_ref_res.bottom, ref.bottom)
    if left >= right or bottom >= top:
        raise NoOverlap(f"{src} does not intersect {ref}")

    n_cols, n_rows = (right - left) // ref.res, (top - bottom) // ref.res
    s_row, s_col = (
        (on_ref_res.top - top) // ref.res,
        (left - on_ref_res.left) // ref.res,
    )
    d_row, d_col = (ref.top - top) // ref.res, (left - ref.left) // ref.res

    out = np.full(ref.shape, nodata, dtype=np.uint8)
    out[d_row : d_row + n_rows, d_col : d_col + n_cols] = resampled[
        s_row : s_row + n_rows, s_col : s_col + n_cols
    ]
    return out
