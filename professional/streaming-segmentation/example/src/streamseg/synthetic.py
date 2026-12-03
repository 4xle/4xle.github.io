"""Synthetic 'height-like' rasters: blobby regions, a gentle gradient and noise.

The output is quantised on purpose. Real survey rasters are often stored at a
fixed precision, which produces many edges with identical weights. Ties are
exactly where a careless out-of-core sort diverges from the in-memory one, so
the test data should be full of them.
"""

import numpy as np


def make_raster(
    height: int,
    width: int,
    *,
    regions: int,
    noise: float,
    quantum: float,
    seed: int,
) -> np.ndarray:
    """Return a float32 raster of shape (height, width).

    Regions are a Voronoi partition with wobbly borders; each region has its
    own mean level. Gaussian noise is added, then values are rounded to the
    nearest multiple of ``quantum`` (pass 0 to skip rounding).
    """
    if height < 1 or width < 1:
        raise ValueError(f"raster must be at least 1x1, got {height}x{width}")
    if regions < 1:
        raise ValueError(f"need at least one region, got {regions}")

    rng = np.random.default_rng(seed)
    seed_y = rng.uniform(0, height, regions)
    seed_x = rng.uniform(0, width, regions)
    levels = rng.uniform(2.0, 30.0, regions)

    yy, xx = np.mgrid[0:height, 0:width].astype(np.float64)
    # A low-frequency warp turns straight Voronoi edges into organic borders.
    wobble = 0.08 * max(height, width)
    wy = yy + wobble * np.sin(xx / (0.21 * width + 1.0))
    wx = xx + wobble * np.cos(yy / (0.17 * height + 1.0))

    best_distance = np.full((height, width), np.inf)
    region = np.zeros((height, width), dtype=np.int64)
    for index in range(regions):
        distance = (wy - seed_y[index]) ** 2 + (wx - seed_x[index]) ** 2
        closer = distance < best_distance
        best_distance[closer] = distance[closer]
        region[closer] = index

    gradient = 3.0 * (yy / max(height - 1, 1))
    values = levels[region] + gradient + rng.normal(0.0, noise, (height, width))
    if quantum > 0:
        values = np.round(values / quantum) * quantum
    return values.astype(np.float32)
