"""Memory measurement for the two-pass clusterer against a hold-everything baseline."""

import tracemalloc
from collections.abc import Callable, Iterator

import numpy as np

from docgraph.cluster import Item, StreamingClusterer
from docgraph.embed import HashingEmbedder
from docgraph.text import normalise_for_match


def synthetic_stream(n: int, pool: list[str]) -> Iterator[Item]:
    for i in range(n):
        yield f"s{i}", normalise_for_match(pool[i % len(pool)])


def peak_bytes(fn: Callable[[], object]) -> int:
    tracemalloc.start()
    tracemalloc.reset_peak()
    fn()
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return peak


def two_pass_peak(n: int, pool: list[str], chunk_size: int = 64) -> int:
    clusterer = StreamingClusterer(HashingEmbedder(), 0.9, chunk_size)
    return peak_bytes(lambda: clusterer.fit(lambda: synthetic_stream(n, pool), lambda *_: None))


def hold_all_peak(n: int, pool: list[str]) -> int:
    """Baseline: embed everything into one (n, d) matrix before touching it."""
    embedder = HashingEmbedder()

    def run() -> None:
        texts = [t for _, t in synthetic_stream(n, pool)]
        matrix = embedder.embed(texts)
        _ = float(np.sum(matrix))

    return peak_bytes(run)
