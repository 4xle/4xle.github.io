"""Tokenising, a deterministic toy embedder, and a from-scratch TF-IDF index.

Both scorers return cosine similarities in [0, 1] so they can be blended.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from collections.abc import Sequence

_WORD = re.compile(r"[a-z0-9]+")

# A real deployment uses a sentence-embedding model, which learns that "sum" and
# "add" mean the same thing. This toy stand-in writes a few of those
# relationships down so that paraphrase matching is visible and testable offline.
CONCEPTS: dict[str, str] = {
    "sum": "add",
    "plus": "add",
    "total": "add",
    "addition": "add",
    "minus": "subtract",
    "difference": "subtract",
    "times": "multiply",
    "product": "multiply",
    "quotient": "divide",
    "split": "divide",
    "root": "sqrt",
    "memo": "note",
    "jot": "note",
    "reminder": "note",
    "write": "create",
    "save": "create",
    "new": "create",
    "find": "search",
    "lookup": "search",
    "remove": "delete",
    "erase": "delete",
    "show": "list",
    "fetch": "get",
    "read": "get",
    "meeting": "event",
    "appointment": "event",
    "schedule": "calendar",
    "bug": "ticket",
    "issue": "ticket",
    "inbox": "email",
    "mail": "email",
    "ship": "release",
    "deploy": "release",
}


def words(text: str) -> list[str]:
    """Lower-case word tokens with a crude plural strip ("notes" -> "note")."""
    tokens = _WORD.findall(text.lower().replace("_", " "))
    return [
        t[:-1] if len(t) > 3 and t.endswith("s") and not t.endswith("ss") else t
        for t in tokens
    ]


def _bucket(feature: str, dimensions: int) -> tuple[int, float]:
    digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
    value = int.from_bytes(digest, "big")
    return value % dimensions, (1.0 if value >> 63 else -1.0)


def _normalise(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vector))
    return vector if norm == 0 else [v / norm for v in vector]


class HashingEmbedder:
    """Signed feature hashing of concepts and character trigrams.

    Deterministic across runs and machines (blake2b, not Python's salted
    ``hash``), so ranking tests are stable.
    """

    def __init__(self, dimensions: int = 512, trigram_weight: float = 0.35) -> None:
        self.dimensions = dimensions
        self.trigram_weight = trigram_weight

    def embed(self, text: str) -> list[float]:
        vector = [0.0] * self.dimensions
        for word in words(text):
            index, sign = _bucket("w:" + CONCEPTS.get(word, word), self.dimensions)
            vector[index] += sign
            padded = f"#{word}#"
            for i in range(len(padded) - 2):
                index, sign = _bucket("t:" + padded[i : i + 3], self.dimensions)
                vector[index] += sign * self.trigram_weight
        return _normalise(vector)


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    """Cosine of two unit vectors, clamped at zero (anti-similarity is just irrelevance)."""
    return max(0.0, sum(x * y for x, y in zip(a, b, strict=True)))


class TfidfIndex:
    """Classic TF-IDF with smoothed IDF and L2-normalised sparse vectors."""

    def __init__(self, documents: Sequence[str]) -> None:
        tokenised = [words(d) for d in documents]
        doc_freq = Counter(term for tokens in tokenised for term in set(tokens))
        n = len(documents)
        self._idf = {
            term: math.log((1 + n) / (1 + df)) + 1.0 for term, df in doc_freq.items()
        }
        self._vectors = [self._vectorise(tokens) for tokens in tokenised]

    def _vectorise(self, tokens: list[str]) -> dict[str, float]:
        counts = Counter(t for t in tokens if t in self._idf)
        weights = {t: c * self._idf[t] for t, c in counts.items()}
        norm = math.sqrt(sum(w * w for w in weights.values()))
        return {t: w / norm for t, w in weights.items()} if norm else {}

    def scores(self, query: str) -> list[float]:
        q = self._vectorise(words(query))
        return [sum(w * doc.get(t, 0.0) for t, w in q.items()) for doc in self._vectors]
