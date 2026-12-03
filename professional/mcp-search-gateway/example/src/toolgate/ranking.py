"""Hybrid tool ranking: 70% semantic similarity, 30% keyword similarity."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from toolgate.catalogue import ToolSpec
from toolgate.text import HashingEmbedder, TfidfIndex, cosine

SEMANTIC_WEIGHT = 0.7


@dataclass(frozen=True)
class Hit:
    name: str
    backend: str
    summary: str
    score: float
    semantic: float
    keyword: float


def document_for(spec: ToolSpec) -> str:
    """The text a tool is indexed under: its name, backend, description and parameters."""
    params = " ".join(spec.input_schema.get("properties", {}))
    return f"{spec.tool} {spec.backend} {spec.description} {params}"


def _scaled(scores: list[float]) -> list[float]:
    """Divide by the best score so both signals span [0, 1] before blending."""
    best = max(scores, default=0.0)
    return scores if best <= 0 else [s / best for s in scores]


class HybridIndex:
    """Indexes tool specs once; answers natural-language queries with ranked hits."""

    def __init__(
        self,
        tools: Sequence[ToolSpec],
        embedder: HashingEmbedder,
        semantic_weight: float = SEMANTIC_WEIGHT,
    ) -> None:
        if not 0.0 <= semantic_weight <= 1.0:
            raise ValueError("semantic_weight must be within [0, 1]")
        self._tools = list(tools)
        self._embedder = embedder
        self._weight = semantic_weight
        documents = [document_for(t) for t in self._tools]
        self._vectors = [embedder.embed(d) for d in documents]
        self._tfidf = TfidfIndex(documents)

    def __len__(self) -> int:
        return len(self._tools)

    def search(self, query: str, limit: int) -> list[Hit]:
        if not self._tools or not query.strip():
            return []
        q = self._embedder.embed(query)
        semantic = _scaled([cosine(q, v) for v in self._vectors])
        keyword = _scaled(self._tfidf.scores(query))
        hits = [
            Hit(
                name=tool.name,
                backend=tool.backend,
                summary=tool.summary,
                score=round(self._weight * s + (1 - self._weight) * k, 3),
                semantic=round(s, 3),
                keyword=round(k, 3),
            )
            for tool, s, k in zip(self._tools, semantic, keyword, strict=True)
        ]
        hits.sort(key=lambda h: (-h.score, h.name))
        return [h for h in hits[:limit] if h.score > 0]
