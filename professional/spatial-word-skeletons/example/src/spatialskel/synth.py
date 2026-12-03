"""Synthetic shapes on the plain 0..100 square, snapped to the integer grid.

Everything is invented: star-shaped blobs and random-walk lines. Coordinates are snapped to
grid units so that the skeleton's integer geometry and a float geometry library see the same
vertices exactly.
"""

from __future__ import annotations

import math
import random

from spatialskel.geometry import Document, Feature, Vertex
from spatialskel.word import SPAN, UNITS_PER_DEGREE


def _clamp(v: float) -> int:
    return max(1, min(SPAN - 2, round(v)))


def blob(fid: str, rng: random.Random, cx: float, cy: float, radius: float, n: int) -> Feature:
    """A star-shaped (hence simple) polygon around a centre; units are degrees."""
    angles = [(i + rng.uniform(0.05, 0.95)) * math.tau / n for i in range(n)]
    ring: list[Vertex] = []
    for angle in angles:
        r = rng.uniform(0.6, 1.0) * radius
        ring.append(
            (
                _clamp((cx + r * math.cos(angle)) * UNITS_PER_DEGREE),
                _clamp((cy + r * math.sin(angle)) * UNITS_PER_DEGREE),
            )
        )
    return Feature(fid, "polygon", (*ring, ring[0]))


def walk(fid: str, rng: random.Random, cx: float, cy: float, length: float, n: int) -> Feature:
    heading = rng.uniform(0, math.tau)
    step = length / max(n - 1, 1)
    x, y = cx, cy
    points: list[Vertex] = []
    for _ in range(n):
        points.append((_clamp(x * UNITS_PER_DEGREE), _clamp(y * UNITS_PER_DEGREE)))
        heading += rng.uniform(-0.5, 0.5)
        x, y = x + step * math.cos(heading), y + step * math.sin(heading)
    return Feature(fid, "line", tuple(points))


def random_feature(fid: str, rng: random.Random, cx: float, cy: float, scale: float) -> Feature:
    """Mostly polygons, some lines, sized by ``scale`` degrees."""
    if rng.random() < 0.7:
        return blob(fid, rng, cx, cy, scale, rng.randint(8, 40))
    return walk(fid, rng, cx, cy, scale * 2, rng.randint(6, 30))


def collection(seed: int, count: int, vertices: tuple[int, int] = (60, 160)) -> Document:
    """A document of polygons with plenty of vertices, like a real boundary file."""
    rng = random.Random(seed)
    features = []
    for index in range(1, count + 1):
        cx, cy = rng.uniform(8, 92), rng.uniform(8, 92)
        features.append(blob(f"F{index}", rng, cx, cy, rng.uniform(1.5, 6), rng.randint(*vertices)))
    return Document(tuple(features))


def pair(seed: int) -> tuple[Feature, Feature]:
    """Two features at a random separation, from overlapping to far apart, plus nesting."""
    rng = random.Random(seed)
    ra, rb = rng.uniform(1, 8), rng.uniform(1, 8)
    ax, ay = rng.uniform(17, 83), rng.uniform(17, 83)
    reach = rng.choice([0.2, 1.0, 2.5]) * (ra + rb)
    angle = rng.uniform(0, math.tau)
    bx = min(83.0, max(17.0, ax + reach * math.cos(angle)))  # keep clear of the domain edge
    by = min(83.0, max(17.0, ay + reach * math.sin(angle)))
    a = random_feature("A", rng, ax, ay, ra)
    if rng.random() < 0.25:  # a smaller feature placed at the centre of the first
        b = blob("B", rng, ax, ay, ra * 0.4, rng.randint(8, 30))
    else:
        b = random_feature("B", rng, bx, by, rb)
    return a, b
