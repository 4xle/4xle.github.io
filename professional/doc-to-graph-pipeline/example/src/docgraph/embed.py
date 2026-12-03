"""Embedding interface and a deterministic hashing embedder (numpy only)."""

import hashlib
import re
from abc import ABC, abstractmethod

import numpy as np

_TOKEN = re.compile(r"[a-z0-9]+")


class Model(ABC):
    """Anything the pipeline has to load once per phase and release afterwards."""

    name: str = "model"

    def load(self) -> None:
        """Acquire weights or connections. Default: nothing to do."""

    def unload(self) -> None:
        """Release them. Default: nothing to do."""


class Embedder(Model):
    name = "embedder"

    @abstractmethod
    def embed(self, texts: list[str]) -> np.ndarray:
        """Return an (n, d) float array of L2-normalised row vectors."""


class HashingEmbedder(Embedder):
    """Bag-of-words with the hashing trick. Stable across processes and platforms."""

    def __init__(self, dim: int = 256) -> None:
        self.dim = dim
        self._slot: dict[str, int] = {}

    def _index(self, token: str) -> int:
        slot = self._slot.get(token)
        if slot is None:
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=4).digest()
            slot = int.from_bytes(digest, "big") % self.dim
            self._slot[token] = slot
        return slot

    def embed(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for row, text in enumerate(texts):
            for token in _TOKEN.findall(text):
                out[row, self._index(token)] += 1.0
        norms = np.linalg.norm(out, axis=1, keepdims=True)
        return out / np.maximum(norms, 1e-9)
