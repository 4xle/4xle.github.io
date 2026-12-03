import numpy as np

from docgraph.bench import hold_all_peak, two_pass_peak
from docgraph.cluster import StreamingClusterer
from docgraph.embed import HashingEmbedder

POOL = [
    "the board approved the budget and the timetable was amended without objection today",
    "garnet trust owns hollin holdings and the register was updated in full session soon",
    "juniper mills audits elm partners while the secretariat circulated the training offer",
    "kestrel works licenses larch trust and the panel endorsed the reporting format again",
]


class SpyEmbedder(HashingEmbedder):
    def __init__(self) -> None:
        super().__init__()
        self.largest = 0

    def embed(self, texts: list[str]) -> np.ndarray:
        self.largest = max(self.largest, len(texts))
        return super().embed(texts)


def test_variants_collapse_to_one_cluster_with_a_member_as_representative() -> None:
    items = [("a", POOL[0]), ("b", POOL[0]), ("c", POOL[1]), ("d", POOL[0])]
    assigned: dict[str, int] = {}
    model = StreamingClusterer(HashingEmbedder(), 0.9, 2).fit(
        lambda: iter(items), lambda i, c: assigned.__setitem__(i, c))
    assert assigned["a"] == assigned["b"] == assigned["d"] != assigned["c"]
    assert sorted(model.sizes) == [1, 3]
    assert set(model.representatives.values()) <= {i for i, _ in items}


def test_two_passes_and_bounded_chunks() -> None:
    spy, calls = SpyEmbedder(), []

    def factory():
        calls.append(1)
        return iter((f"s{i}", POOL[i % 4]) for i in range(500))

    StreamingClusterer(spy, 0.9, 32).fit(factory, lambda *_: None)
    assert len(calls) == 2
    assert spy.largest == 32


def test_memory_does_not_grow_with_input_size() -> None:
    small = two_pass_peak(1_000, POOL)
    large = two_pass_peak(8_000, POOL)
    assert large < small * 1.25
    assert large * 5 < hold_all_peak(8_000, POOL)


def test_empty_stream() -> None:
    model = StreamingClusterer(HashingEmbedder()).fit(lambda: iter(()), lambda *_: None)
    assert model.sizes == [] and model.representatives == {}


def test_deterministic() -> None:
    items = [(f"s{i}", POOL[i % 4]) for i in range(40)]
    runs = []
    for _ in range(2):
        out: list[tuple[str, int]] = []
        StreamingClusterer(HashingEmbedder(), 0.9, 8).fit(
            lambda: iter(items), lambda i, c: out.append((i, c)))
        runs.append(out)
    assert runs[0] == runs[1]
