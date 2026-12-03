"""Fixed-width words on a nesting 10x10 grid.

The world is a plain square: both axes run over ``[0, DOMAIN)`` and are quantised to
integers in ``[0, SPAN)``. A point becomes a word of ``DEPTH`` chunks. Chunk ``i`` holds
the ``i``-th decimal digit of the integer x and the ``i``-th digit of the integer y, so it
names one cell of a 10x10 grid inside the cell named by the chunks before it.

Consequences, each covered by a test:

* a word that is a prefix of another names a cell containing it (containment candidate);
* the length of the shared prefix bounds the distance between two points;
* the first differing chunk gives the direction by a table lookup;
* sorting words by chunk order walks a Z-order curve, so sorted neighbours tend to be near.

Text form: each chunk is two digits, ``yx`` (north digit first), joined by dots.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

DEPTH = 6
BASE = 10
SPAN = BASE**DEPTH  # integer units per axis
DOMAIN = 100  # the plain lon/lat square is 0..100 on each axis
UNITS_PER_DEGREE = SPAN // DOMAIN  # 10_000, so one unit is 1e-4

Chunk = tuple[int, int]  # (x digit, y digit)

_WORD_RE = re.compile(r"^\d\d(?:\.\d\d)*$")
EMPTY_TEXT = "~"

# Direction of "other" relative to "self", keyed by (sign of dx, sign of dy).
DIRECTION: dict[tuple[int, int], str] = {
    (0, 0): "same",
    (1, 0): "E",
    (-1, 0): "W",
    (0, 1): "N",
    (0, -1): "S",
    (1, 1): "NE",
    (-1, 1): "NW",
    (1, -1): "SE",
    (-1, -1): "SW",
}


def sign(value: int) -> int:
    return (value > 0) - (value < 0)


def quantise(value: float) -> int | None:
    """Return the integer grid unit for a coordinate, or None when out of the domain."""
    if not 0 <= value < DOMAIN:
        return None
    return round(value * UNITS_PER_DEGREE)


def to_float(units: int) -> float:
    return units / UNITS_PER_DEGREE


@dataclass(frozen=True, order=False)
class Word:
    chunks: tuple[Chunk, ...]

    def __len__(self) -> int:
        return len(self.chunks)

    @property
    def text(self) -> str:
        if not self.chunks:
            return EMPTY_TEXT
        return ".".join(f"{y}{x}" for x, y in self.chunks)

    @property
    def sort_key(self) -> tuple[tuple[int, int], ...]:
        """Z-order key: compare chunk by chunk, north digit before east digit."""
        return tuple((y, x) for x, y in self.chunks)

    def truncate(self, depth: int) -> Word:
        return Word(self.chunks[:depth])

    def is_prefix_of(self, other: Word) -> bool:
        return other.chunks[: len(self.chunks)] == self.chunks

    def shared_prefix(self, other: Word) -> int:
        count = 0
        for mine, theirs in zip(self.chunks, other.chunks):
            if mine != theirs:
                break
            count += 1
        return count

    def direction_to(self, other: Word) -> str:
        """Direction of ``other`` from ``self``: one table lookup at the first differing chunk."""
        index = self.shared_prefix(other)
        if index >= min(len(self), len(other)):
            return DIRECTION[(0, 0)]
        (ax, ay), (bx, by) = self.chunks[index], other.chunks[index]
        return DIRECTION[(sign(bx - ax), sign(by - ay))]

    def rect(self) -> tuple[int, int, int, int]:
        """Closed cell rectangle (x0, y0, x1, y1) in integer units."""
        x0 = y0 = 0
        for xd, yd in self.chunks:
            x0, y0 = x0 * BASE + xd, y0 * BASE + yd
        size = BASE ** (DEPTH - len(self.chunks))
        x0, y0 = x0 * size, y0 * size
        return (x0, y0, x0 + size, y0 + size)


def encode(x_units: int, y_units: int, depth: int = DEPTH) -> Word:
    """Encode integer grid units (0 <= v < SPAN) into a word of ``depth`` chunks."""
    if not (0 <= x_units < SPAN and 0 <= y_units < SPAN):
        raise ValueError(f"units out of range: {x_units}, {y_units}")
    chunks = []
    for i in range(depth):
        place = BASE ** (DEPTH - 1 - i)
        chunks.append(((x_units // place) % BASE, (y_units // place) % BASE))
    return Word(tuple(chunks))


def parse_word(text: str) -> Word | None:
    if text == EMPTY_TEXT:
        return Word(())
    if not _WORD_RE.match(text):
        return None
    pairs = text.split(".")
    return Word(tuple((int(p[1]), int(p[0])) for p in pairs))


def cell_diagonal(depth: int) -> float:
    """Longest distance between two points in one cell at ``depth``, in degrees."""
    return (2**0.5) * DOMAIN / BASE**depth
