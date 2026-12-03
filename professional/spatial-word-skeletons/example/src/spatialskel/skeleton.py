"""Skeleton rows: the compact text an agent reads instead of raw coordinates.

Row grammar (one row per feature):

    F3 poly n=96 W=42.17 C=03,04,13 #8c1f      cover cell + occupied child cells
    L2 line n=80 W=42 P=03>04>14 #51ab         cover cell + cell path in traversal order
    F1 point n=1 W=42.17.08.33.91.50 #77d0     the full word

``W`` is the cover: the longest word prefix shared by every vertex, so the whole feature
lies inside that cell (``~`` when the vertices straddle a top-level boundary). ``C``/``P`` are
the occupied cells written as suffixes relative to the cover; the depth is the deepest one
that needs at most ``MAX_CELLS`` cells, or a fixed number of levels below the cover when
asked. ``n`` is the vertex count, which is what ``expand`` ranges refer to. ``#`` is the
integrity tag of the feature's vertices.

This is lossy by construction: the shape is only known up to the cells it touches.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from spatialskel.cells import (
    boundary_cells,
    cell_word,
    common_prefix_depth,
    interior_cells,
)
from spatialskel.geometry import Document, Feature
from spatialskel.word import DEPTH, Word, encode, parse_word

MAX_CELLS = 32  # adaptive depth stops before a feature would need more cells than this
_ROW_RE = re.compile(
    r"^(?P<fid>\w+) (?P<kind>poly|line|point) n=(?P<n>\d+) W=(?P<cover>\S+)"
    r"(?: (?P<mark>[CP])=(?P<cells>\S*))? #(?P<tag>[0-9a-f]{4})$"
)
_KIND_NAMES = {"poly": "polygon", "line": "line", "point": "point"}
_KIND_ABBREV = {"polygon": "poly", "line": "line", "point": "point"}

LEGEND = (
    "# read: W = cover cell (word of yx digit pairs; north digit first), shared by every vertex.\n"
    "# C = occupied child cells, P = cell path in order, both relative to W. n = vertex count.\n"
    "# #xxxx = integrity tag. Vertices are elided: expand a range to see them."
)


@dataclass(frozen=True)
class Skeleton:
    fid: str
    kind: str
    n_vertices: int
    cover: Word
    cells: tuple[Word, ...]  # absolute words; empty for a point
    tag: str

    def rects(self) -> list[tuple[int, int, int, int]]:
        """Rectangles that together contain the feature (a superset of its footprint)."""
        if not self.cells:
            return [self.cover.rect()]
        return [cell.rect() for cell in self.cells]


def _cells_at(feature: Feature, depth: int, cap: int | None) -> list[tuple[int, int]] | None:
    """Occupied cells at ``depth``; None when there would be more than ``cap``."""
    path = boundary_cells(feature.vertices, depth)
    if cap is not None and len(path) > cap:
        return None
    if feature.kind == "polygon":
        path += interior_cells(feature.vertices, depth, set(path))
        path.sort(key=lambda c: cell_word(c, depth).sort_key)
    if cap is not None and len(path) > cap:
        return None
    return path


def _choose_cells(feature: Feature, cover_depth: int, levels: int | None):
    """Fixed ``levels`` below the cover, or the deepest level that stays under MAX_CELLS."""
    if levels is not None:
        depth = min(cover_depth + max(levels, 1), DEPTH)
        return depth, _cells_at(feature, depth, None) or []
    depth = min(cover_depth + 1, DEPTH)
    best = (depth, _cells_at(feature, depth, None) or [])
    while depth < DEPTH:
        trial = _cells_at(feature, depth + 1, MAX_CELLS)
        if trial is None:
            break
        depth += 1
        best = (depth, trial)
    return best


def build_skeleton(feature: Feature, levels: int | None = None) -> Skeleton:
    words = [encode(x, y) for x, y in feature.vertices]
    cover_depth = common_prefix_depth(words)
    cover = words[0].truncate(cover_depth)
    if feature.kind == "point":
        return Skeleton(feature.fid, "point", 1, words[0], (), feature.tag)
    depth, path = _choose_cells(feature, cover_depth, levels)
    cells = tuple(cell_word(c, depth) for c in path)
    return Skeleton(feature.fid, feature.kind, len(feature.vertices), cover, cells, feature.tag)


def render_row(sk: Skeleton) -> str:
    head = f"{sk.fid} {_KIND_ABBREV[sk.kind]} n={sk.n_vertices} W={sk.cover.text}"
    if sk.kind == "point":
        return f"{head} #{sk.tag}"
    skip = len(sk.cover)
    suffixes = [Word(c.chunks[skip:]).text for c in sk.cells]
    if sk.kind == "polygon":
        return f"{head} C={','.join(suffixes)} #{sk.tag}"
    return f"{head} P={'>'.join(suffixes)} #{sk.tag}"


def parse_row(text: str) -> Skeleton | None:
    """Read a row back. The skeleton is self-contained: relations need nothing else."""
    m = _ROW_RE.match(text.strip())
    if m is None:
        return None
    cover = parse_word(m["cover"])
    if cover is None:
        return None
    kind = _KIND_NAMES[m["kind"]]
    cells: list[Word] = []
    if m["cells"]:
        sep = "," if m["mark"] == "C" else ">"
        for suffix in m["cells"].split(sep):
            tail = parse_word(suffix)
            if tail is None:
                return None
            cells.append(Word(cover.chunks + tail.chunks))
    return Skeleton(m["fid"], kind, int(m["n"]), cover, tuple(cells), m["tag"])


def render_document(doc: Document, name: str, levels: int | None = None) -> str:
    vertices = sum(len(f.vertices) for f in doc.features)
    header = f"# skeleton of {name}: {len(doc.features)} features, {vertices} vertices #{doc.tag}"
    rows = [render_row(build_skeleton(f, levels)) for f in doc.features]
    return "\n".join([header, LEGEND, *rows]) + "\n"


class StaleSkeleton(Exception):
    """The source changed after the skeleton was rendered."""


def expand(feature: Feature, start: int, end: int, expected_tag: str | None = None) -> list[str]:
    """Numbered raw vertices in ``[start, end)``: progressive disclosure, one range at a time."""
    if expected_tag is not None and expected_tag != feature.tag:
        raise StaleSkeleton(
            f"{feature.fid}: skeleton tag {expected_tag} does not match source tag {feature.tag}"
        )
    if not 0 <= start < end <= len(feature.vertices):
        raise IndexError(f"range {start}..{end} outside 0..{len(feature.vertices)}")
    points = feature.floats()
    return [f"{i}: {points[i][0]:.4f} {points[i][1]:.4f}" for i in range(start, end)]

