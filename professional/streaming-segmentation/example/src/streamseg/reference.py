"""A deliberately plain, pure-Python Felzenszwalb used only as a test oracle.

It shares no code with the fast paths: edges come from nested loops over the
whole blurred image, sorting is Python's ``sorted``, and the union-find is a
list-based class with full path compression. If the vectorised strip builder,
the Parquet spill, the k-way merge or the Numba kernels disagree with this on
any pixel, a test fails. It is far too slow for anything but small rasters.
"""

import numpy as np
from scipy.ndimage import gaussian_filter
from streamseg.edges import DIRECTIONS, GAUSSIAN_TRUNCATE
from streamseg.segment import Params


class _DisjointSets:
    def __init__(self, n: int) -> None:
        self.parent = list(range(n))
        self.size = [1] * n
        self.internal = [0.0] * n

    def find(self, x: int) -> int:
        root = x
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[x] != root:
            self.parent[x], x = root, self.parent[x]
        return root

    def union(self, a: int, b: int, weight: float) -> None:
        if self.size[a] < self.size[b]:
            a, b = b, a
        self.parent[b] = a
        self.size[a] += self.size[b]
        self.internal[a] = weight


def reference_segment(image: np.ndarray, params: Params) -> np.ndarray:
    height, width = image.shape
    if params.sigma > 0:
        blurred = gaussian_filter(
            image.astype(np.float64),
            sigma=params.sigma,
            mode="reflect",
            truncate=GAUSSIAN_TRUNCATE,
        ).astype(np.float32)
    else:
        blurred = image.astype(np.float32)

    edges: list[tuple[float, int, int, int]] = []
    for y in range(height):
        for x in range(width):
            for direction, (dy, dx) in enumerate(DIRECTIONS):
                ny, nx = y + dy, x + dx
                if ny < height and 0 <= nx < width:
                    weight = float(np.abs(blurred[y, x] - blurred[ny, nx]))
                    src = y * width + x
                    edges.append((weight, src * 4 + direction, src, ny * width + nx))
    edges.sort()

    sets = _DisjointSets(height * width)
    for weight, _, u, v in edges:
        a, b = sets.find(u), sets.find(v)
        if a == b:
            continue
        if (
            weight <= sets.internal[a] + params.scale / sets.size[a]
            and weight <= sets.internal[b] + params.scale / sets.size[b]
        ):
            sets.union(a, b, weight)
    for _, _, u, v in edges:
        a, b = sets.find(u), sets.find(v)
        if a != b and (
            sets.size[a] < params.min_size or sets.size[b] < params.min_size
        ):
            sets.union(a, b, sets.internal[a])

    labels: dict[int, int] = {}
    out = np.empty(height * width, dtype=np.int32)
    for i in range(height * width):
        out[i] = labels.setdefault(sets.find(i), len(labels))
    return out.reshape(height, width)
