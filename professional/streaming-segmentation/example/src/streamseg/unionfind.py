"""Union-find state and the two Felzenszwalb merge passes, compiled with Numba.

The state is three flat arrays indexed by pixel id - 20 bytes per pixel. That
is the one structure that must stay in memory for the whole raster; edges,
which outnumber pixels four to one, never do.

Both passes consume edges in (weight, edge_id) order, one batch at a time,
and mutate the state in place. Feeding the same edges in the same order in
one batch or in a thousand gives the same partition, which is why streaming
can match the in-memory result exactly.
"""

from dataclasses import dataclass

import numpy as np
from numba import njit


@dataclass(frozen=True)
class UnionFind:
    """Disjoint sets over pixels, plus Felzenszwalb's per-component internal difference."""

    width: int
    parent: np.ndarray  # int64, parent[i] == i for roots
    size: np.ndarray  # int64, valid at roots
    internal: np.ndarray  # float32, max MST edge inside the component, valid at roots

    @classmethod
    def for_raster(cls, height: int, width: int) -> "UnionFind":
        n = height * width
        return cls(
            width=width,
            parent=np.arange(n, dtype=np.int64),
            size=np.ones(n, dtype=np.int64),
            internal=np.zeros(n, dtype=np.float32),
        )

    def merge_batch(self, weight: np.ndarray, edge_id: np.ndarray, scale: float) -> int:
        """Main pass over one sorted batch. Returns the number of merges."""
        return _merge_pass(
            weight, edge_id, self.width, self.parent, self.size, self.internal, scale
        )

    def absorb_small_batch(self, edge_id: np.ndarray, min_size: int) -> int:
        """Clean-up pass: join any component below ``min_size`` to its cheapest neighbour."""
        return _small_pass(edge_id, self.width, self.parent, self.size, min_size)

    def labels(self, height: int) -> np.ndarray:
        """Canonical labels: 0, 1, 2... in order of first appearance in raster scan."""
        return _canonical_labels(self.parent).reshape(height, self.width)


@njit(cache=True)
def _find(parent: np.ndarray, x: int) -> int:
    # Path halving: every node visited is pointed at its grandparent.
    while parent[x] != x:
        parent[x] = parent[parent[x]]
        x = parent[x]
    return x


@njit(cache=True)
def _endpoints(edge_id: int, width: int) -> tuple[int, int]:
    src = edge_id >> 2
    direction = edge_id & 3
    match direction:
        case 0:
            return src, src + 1
        case 1:
            return src, src + width
        case 2:
            return src, src + width + 1
        case _:
            return src, src + width - 1


@njit(cache=True)
def _link(parent: np.ndarray, size: np.ndarray, a: int, b: int) -> int:
    # Union by size; returns the surviving root.
    if size[a] < size[b]:
        a, b = b, a
    parent[b] = a
    size[a] += size[b]
    return a


@njit(cache=True)
def _merge_pass(
    weight: np.ndarray,
    edge_id: np.ndarray,
    width: int,
    parent: np.ndarray,
    size: np.ndarray,
    internal: np.ndarray,
    scale: float,
) -> int:
    merges = 0
    for i in range(edge_id.shape[0]):
        u, v = _endpoints(edge_id[i], width)
        a = _find(parent, u)
        b = _find(parent, v)
        if a == b:
            continue
        w = weight[i]
        # Felzenszwalb's predicate: join when the edge is no heavier than the
        # internal variation of both sides, relaxed by scale / size.
        if w <= internal[a] + scale / size[a] and w <= internal[b] + scale / size[b]:
            root = _link(parent, size, a, b)
            # Edges arrive in ascending order, so w is the new maximum.
            internal[root] = w
            merges += 1
    return merges


@njit(cache=True)
def _small_pass(
    edge_id: np.ndarray, width: int, parent: np.ndarray, size: np.ndarray, min_size: int
) -> int:
    merges = 0
    for i in range(edge_id.shape[0]):
        u, v = _endpoints(edge_id[i], width)
        a = _find(parent, u)
        b = _find(parent, v)
        if a != b and (size[a] < min_size or size[b] < min_size):
            _link(parent, size, a, b)
            merges += 1
    return merges


@njit(cache=True)
def _canonical_labels(parent: np.ndarray) -> np.ndarray:
    n = parent.shape[0]
    label_of_root = np.full(n, -1, dtype=np.int64)
    out = np.empty(n, dtype=np.int32)
    next_label = 0
    for i in range(n):
        root = _find(parent, i)
        if label_of_root[root] < 0:
            label_of_root[root] = next_label
            next_label += 1
        out[i] = label_of_root[root]
    return out
