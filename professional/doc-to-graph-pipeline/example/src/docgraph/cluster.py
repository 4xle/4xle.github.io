"""Streaming two-pass clustering with flat memory.

Pass 1 streams embeddings and grows a set of centroids (leader clustering: join the
nearest centroid at or above the threshold, otherwise start a new one). Pass 2
streams again, assigns every item to its nearest *final* centroid and keeps the best
member per cluster as the representative. Memory is O(k*d + chunk*d), never O(n*d).
"""

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field

import numpy as np

from docgraph.embed import Embedder

Item = tuple[str, str]  # (item_id, text)
StreamFactory = Callable[[], Iterable[Item]]
AssignSink = Callable[[str, int], None]


@dataclass
class ClusterModel:
    centroids: np.ndarray
    sizes: list[int]
    representatives: dict[int, str] = field(default_factory=dict)  # cluster -> item_id


def _chunks(stream: Iterable[Item], size: int) -> Iterator[list[Item]]:
    chunk: list[Item] = []
    for item in stream:
        chunk.append(item)
        if len(chunk) == size:
            yield chunk
            chunk = []
    if chunk:
        yield chunk


class StreamingClusterer:
    def __init__(self, embedder: Embedder, threshold: float = 0.9, chunk_size: int = 64) -> None:
        self._embedder = embedder
        self._threshold = threshold
        self._chunk = chunk_size

    def fit(self, make_stream: StreamFactory, sink: AssignSink) -> ClusterModel:
        model = self._pass_one(make_stream())
        self._pass_two(make_stream(), model, sink)
        return model

    def _pass_one(self, stream: Iterable[Item]) -> ClusterModel:
        sums = np.zeros((0, 0), dtype=np.float32)
        sizes: list[int] = []
        for chunk in _chunks(stream, self._chunk):
            vectors = self._embedder.embed([text for _, text in chunk])
            for vec in vectors:
                sums = self._place(sums, sizes, vec)
        return ClusterModel(_unit_rows(sums), sizes)

    def _place(self, sums: np.ndarray, sizes: list[int], vec: np.ndarray) -> np.ndarray:
        if len(sizes) == 0:
            sizes.append(1)
            return vec[None, :].copy()
        sims = _unit_rows(sums) @ vec
        best = int(np.argmax(sims))
        if sims[best] >= self._threshold:
            sums[best] += vec
            sizes[best] += 1
            return sums
        sizes.append(1)
        return np.vstack([sums, vec[None, :]])

    def _pass_two(self, stream: Iterable[Item], model: ClusterModel, sink: AssignSink) -> None:
        sizes = [0] * len(model.sizes)
        best_sim = [-1.0] * len(model.sizes)
        for chunk in _chunks(stream, self._chunk):
            vectors = self._embedder.embed([text for _, text in chunk])
            sims = vectors @ model.centroids.T
            for (item_id, _), row in zip(chunk, sims):
                c = int(np.argmax(row))
                sizes[c] += 1
                sink(item_id, c)
                if row[c] > best_sim[c]:
                    best_sim[c] = float(row[c])
                    model.representatives[c] = item_id
        model.sizes = sizes


def _unit_rows(matrix: np.ndarray) -> np.ndarray:
    if matrix.size == 0:
        return matrix
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    return matrix / np.maximum(norms, 1e-9)
