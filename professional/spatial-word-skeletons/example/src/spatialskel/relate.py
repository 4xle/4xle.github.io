"""Coarse relations answered from two skeletons alone.

What a skeleton can say for certain:

* ``disjoint`` is certain when no occupied cell of one touches an occupied cell of the other
  (cells are closed rectangles; every feature lies inside the union of its cells);
* the nearest-cell direction is certain on every axis the first differing chunk resolves.

What it can only suggest, and sometimes gets wrong:

* "not disjoint" is a candidate for intersection, never a proof;
* cover nesting (one cover word a prefix of the other) is a containment candidate.
"""

from __future__ import annotations

from dataclasses import dataclass

from spatialskel.cells import rects_intersect
from spatialskel.skeleton import Skeleton
from spatialskel.word import DIRECTION, SPAN, Word, encode

_DIRECTION_TO_SIGNS = {name: signs for signs, name in DIRECTION.items()}


@dataclass(frozen=True)
class Relation:
    direction: str  # of b from a, from the first differing chunk of the centre words
    disjoint: bool  # certain when True
    nesting: str  # "same_cover", "b_in_a_cover", "a_in_b_cover" or "separate_covers"

    def render(self, a: str, b: str) -> str:
        verdict = "disjoint" if self.disjoint else "candidate"
        return f"{a} -> {b}: {self.direction}, {verdict}, {self.nesting}"


def centre_word(sk: Skeleton) -> Word:
    rects = sk.rects()
    x0 = min(r[0] for r in rects)
    y0 = min(r[1] for r in rects)
    x1 = max(r[2] for r in rects)
    y1 = max(r[3] for r in rects)
    return encode(min((x0 + x1) // 2, SPAN - 1), min((y0 + y1) // 2, SPAN - 1))


def cover_nesting(a: Skeleton, b: Skeleton) -> str:
    if a.cover == b.cover:
        return "same_cover"
    if a.cover.is_prefix_of(b.cover):
        return "b_in_a_cover"
    if b.cover.is_prefix_of(a.cover):
        return "a_in_b_cover"
    return "separate_covers"


def cells_disjoint(a: Skeleton, b: Skeleton) -> bool:
    b_rects = b.rects()
    return not any(rects_intersect(ra, rb) for ra in a.rects() for rb in b_rects)


def relate(a: Skeleton, b: Skeleton) -> Relation:
    direction = centre_word(a).direction_to(centre_word(b))
    return Relation(direction, cells_disjoint(a, b), cover_nesting(a, b))


def resolved_axes(direction: str) -> tuple[int, int]:
    """Signs (dx, dy) a direction name resolves; 0 means unresolved or equal."""
    return _DIRECTION_TO_SIGNS[direction]

