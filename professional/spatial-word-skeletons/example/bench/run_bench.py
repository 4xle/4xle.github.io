"""Skeleton versus raw on relational questions, verified with shapely.

Run from the example directory:  uv run python bench/run_bench.py

A deterministic answerer reads only the skeleton text of two features and answers three
questions. Ground truth comes from shapely on the raw vertices. The answerer may say
"unknown" and that counts as abstaining, not as a wrong answer. Everything is synthetic.
"""

from __future__ import annotations

import time
from statistics import mean

from shapely.geometry import LineString, Polygon

from spatialskel.geometry import Document, to_geojson
from spatialskel.relate import relate, resolved_axes
from spatialskel.skeleton import build_skeleton, parse_row, render_document, render_row
from spatialskel.synth import collection, pair

PAIRS = 400
FILES = 20


def shape(feature):
    coords = feature.floats()
    return Polygon(coords) if feature.kind == "polygon" else LineString(coords)


def sign(v: float) -> int:
    return (v > 0) - (v < 0)


def size_table() -> list[tuple[int, int, int]]:
    rows = []
    for seed in range(FILES):
        doc = collection(seed, 14)
        raw = len(to_geojson(doc).encode("utf-8"))
        skeleton = len(render_document(doc, "f.geojson").encode("utf-8"))
        rows.append((len(doc.features), raw, skeleton))
    return rows


def answer_quality() -> dict[str, float]:
    disjoint_claims = disjoint_wrong = truly_disjoint = 0
    axis_checks = axis_right = 0
    intersect_unknown = 0
    elapsed = []
    for seed in range(PAIRS):
        a, b = pair(seed)
        ga, gb = shape(a), shape(b)
        # the answerer sees rows only, parsed back from text
        sa, sb = parse_row(render_row(build_skeleton(a))), parse_row(render_row(build_skeleton(b)))
        start = time.perf_counter()
        result = relate(sa, sb)
        elapsed.append(time.perf_counter() - start)
        hit = ga.intersects(gb)
        truly_disjoint += not hit
        if result.disjoint:
            disjoint_claims += 1
            disjoint_wrong += hit
        else:
            intersect_unknown += 1  # skeleton can only say "candidate"
        ca, cb = ga.centroid, gb.centroid
        for got, truth in zip(resolved_axes(result.direction), (cb.x - ca.x, cb.y - ca.y)):
            if got:
                axis_checks += 1
                axis_right += got == sign(truth)
    return {
        "pairs": PAIRS,
        "truly_disjoint": truly_disjoint,
        "disjoint_claims": disjoint_claims,
        "disjoint_wrong": disjoint_wrong,
        "disjoint_recall": disjoint_claims / truly_disjoint,
        "candidates": intersect_unknown,
        "axis_checks": axis_checks,
        "axis_right": axis_right,
        "relate_ms": mean(elapsed) * 1000,
    }


def main() -> None:
    rows = size_table()
    raw = sum(r[1] for r in rows)
    skel = sum(r[2] for r in rows)
    print(f"size: {FILES} files of 14 polygons each (60-160 vertices)")
    print(f"  raw GeoJSON  {raw / FILES:,.0f} bytes mean")
    print(f"  skeleton     {skel / FILES:,.0f} bytes mean   ({raw / skel:.1f}x smaller)")
    q = answer_quality()
    print(f"relations: {q['pairs']} generated pairs")
    print(f"  certified disjoint {q['disjoint_claims']} of {q['truly_disjoint']} truly disjoint "
          f"(recall {q['disjoint_recall']:.1%}); wrong claims: {q['disjoint_wrong']}")
    print(f"  'candidate' (cannot rule out contact): {q['candidates']}")
    print(f"  resolved direction axes correct: {q['axis_right']} of {q['axis_checks']} "
          "(centroid sign)")
    print(f"  relate() mean {q['relate_ms']:.2f} ms per pair")


if __name__ == "__main__":
    main()
