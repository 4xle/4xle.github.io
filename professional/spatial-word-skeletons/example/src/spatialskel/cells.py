"""Exact integer geometry for cells: segment/rectangle tests and occupancy.

All arithmetic is on integers, so a cell that a line touches is never missed by float
rounding. That matters because a missed cell would let the skeleton claim "disjoint"
wrongly.
"""

from __future__ import annotations

from spatialskel.geometry import Vertex
from spatialskel.word import BASE, DEPTH, Word, encode

Rect = tuple[int, int, int, int]


def _orient(a: Vertex, b: Vertex, c: Vertex) -> int:
    value = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    return (value > 0) - (value < 0)


def _within_box(a: Vertex, b: Vertex, c: Vertex) -> bool:
    return min(a[0], b[0]) <= c[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= c[1] <= max(a[1], b[1])


def segments_intersect(p1: Vertex, p2: Vertex, p3: Vertex, p4: Vertex) -> bool:
    o1, o2 = _orient(p1, p2, p3), _orient(p1, p2, p4)
    o3, o4 = _orient(p3, p4, p1), _orient(p3, p4, p2)
    if o1 != o2 and o3 != o4:
        return True
    return (
        (o1 == 0 and _within_box(p1, p2, p3))
        or (o2 == 0 and _within_box(p1, p2, p4))
        or (o3 == 0 and _within_box(p3, p4, p1))
        or (o4 == 0 and _within_box(p3, p4, p2))
    )


def point_in_rect(p: Vertex, rect: Rect) -> bool:
    return rect[0] <= p[0] <= rect[2] and rect[1] <= p[1] <= rect[3]


def segment_hits_rect(p: Vertex, q: Vertex, rect: Rect) -> bool:
    x0, y0, x1, y1 = rect
    if max(p[0], q[0]) < x0 or min(p[0], q[0]) > x1:
        return False
    if max(p[1], q[1]) < y0 or min(p[1], q[1]) > y1:
        return False
    if point_in_rect(p, rect) or point_in_rect(q, rect):
        return True
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    return any(segments_intersect(p, q, corners[i], corners[(i + 1) % 4]) for i in range(4))


def rects_intersect(a: Rect, b: Rect) -> bool:
    """Closed rectangles: touching along an edge or corner counts as intersecting."""
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def point_in_ring(x2: int, y2: int, ring: tuple[Vertex, ...]) -> bool:
    """Even-odd test for a point given in doubled units, against a ring (doubled inside)."""
    inside = False
    for i in range(len(ring) - 1):
        ax, ay = ring[i][0] * 2, ring[i][1] * 2
        bx, by = ring[i + 1][0] * 2, ring[i + 1][1] * 2
        if (ay > y2) == (by > y2):
            continue
        # x of the edge at height y2, compared without division
        lhs = (x2 - ax) * (by - ay)
        rhs = (bx - ax) * (y2 - ay)
        if (lhs < rhs) == (by > ay):
            inside = not inside
    return inside


def common_prefix_depth(words: list[Word]) -> int:
    first = words[0]
    depth = len(first)
    for other in words[1:]:
        depth = min(depth, first.shared_prefix(other))
    return depth


def _cell_range(lo: int, hi: int, size: int, limit: int) -> range:
    return range(max(lo // size, 0), min(hi // size, limit - 1) + 1)


def boundary_cells(
    vertices: tuple[Vertex, ...], depth: int
) -> list[tuple[int, int]]:
    """Cells at ``depth`` touched by any edge, in traversal order, without repeats."""
    size = BASE ** (DEPTH - depth)
    limit = BASE**depth
    seen: set[tuple[int, int]] = set()
    ordered: list[tuple[int, int]] = []
    for p, q in zip(vertices, vertices[1:]):
        found = []
        for cx in _cell_range(min(p[0], q[0]), max(p[0], q[0]), size, limit):
            for cy in _cell_range(min(p[1], q[1]), max(p[1], q[1]), size, limit):
                rect = (cx * size, cy * size, (cx + 1) * size, (cy + 1) * size)
                if segment_hits_rect(p, q, rect):
                    found.append((cx, cy))
        # order along the edge by distance of the cell centre from the start
        found.sort(key=lambda c: (c[0] * size - p[0]) ** 2 + (c[1] * size - p[1]) ** 2)
        for cell in found:
            if cell not in seen:
                seen.add(cell)
                ordered.append(cell)
    if len(vertices) == 1:
        cell = (vertices[0][0] // size, vertices[0][1] // size)
        ordered.append(cell)
    return ordered


def interior_cells(
    ring: tuple[Vertex, ...], depth: int, boundary: set[tuple[int, int]]
) -> list[tuple[int, int]]:
    """Cells wholly inside the ring: no edge touches them and their centre is inside."""
    size = BASE ** (DEPTH - depth)
    limit = BASE**depth
    xs, ys = [v[0] for v in ring], [v[1] for v in ring]
    out = []
    for cx in _cell_range(min(xs), max(xs), size, limit):
        for cy in _cell_range(min(ys), max(ys), size, limit):
            if (cx, cy) in boundary:
                continue
            if point_in_ring(cx * 2 * size + size, cy * 2 * size + size, ring):
                out.append((cx, cy))
    return out


def cell_word(cell: tuple[int, int], depth: int) -> Word:
    size = BASE ** (DEPTH - depth)
    return encode(cell[0] * size, cell[1] * size, depth)
