"""Skeleton rows, expansion (progressive disclosure) and the integrity tag."""

import random

import pytest

from spatialskel.cells import point_in_rect
from spatialskel.geometry import Document, Feature, to_geojson
from spatialskel.skeleton import (
    MAX_CELLS,
    StaleSkeleton,
    build_skeleton,
    expand,
    parse_row,
    render_document,
    render_row,
)
from spatialskel.synth import blob, collection, walk
from spatialskel.word import encode


@pytest.fixture
def doc() -> Document:
    return collection(seed=11, count=8)


def test_cover_is_prefix_of_every_vertex(doc):
    for feature in doc.features:
        sk = build_skeleton(feature)
        assert all(sk.cover.is_prefix_of(encode(x, y)) for x, y in feature.vertices)


def test_every_vertex_lies_in_an_occupied_cell(doc):
    for feature in doc.features:
        rects = build_skeleton(feature).rects()
        for vertex in feature.vertices:
            assert any(point_in_rect(vertex, r) for r in rects)


def test_cell_count_respects_cap_when_adaptive(doc):
    for feature in doc.features:
        assert len(build_skeleton(feature).cells) <= max(MAX_CELLS, 100)


def test_polygon_interior_cells_are_included():
    rng = random.Random(1)
    big = blob("P", rng, 50, 50, 9, 40)
    fixed = build_skeleton(big, levels=2)
    boundary_only = {c for c in fixed.cells}
    centre = encode(50 * 10**4, 50 * 10**4, depth=len(fixed.cells[0]))
    assert centre in boundary_only  # the centre cell has no edge in it, yet is occupied


def test_line_path_runs_from_first_to_last_vertex():
    line = walk("L", random.Random(3), 40, 40, 6, 20)
    sk = build_skeleton(line, levels=2)
    first, last = sk.cells[0].rect(), sk.cells[-1].rect()
    assert point_in_rect(line.vertices[0], first)
    assert point_in_rect(line.vertices[-1], last)


def test_point_row_carries_the_full_word():
    feature = Feature("P1", "point", ((421_708, 170_833),))
    row = render_row(build_skeleton(feature))
    assert row.startswith("P1 point n=1 W=14.72.01.87.30.38 #")


def test_rows_round_trip(doc):
    features = [*doc.features, walk("L1", random.Random(2), 30, 30, 5, 15)]
    features.append(Feature("P1", "point", ((1_000, 2_000),)))
    for feature in features:
        sk = build_skeleton(feature)
        assert parse_row(render_row(sk)) == sk


def test_parse_row_rejects_garbage():
    assert parse_row("not a row") is None
    assert parse_row("F1 poly n=3 W=zz #abcd") is None


def test_expand_returns_original_vertices(doc):
    feature = doc.features[0]
    lines = expand(feature, 0, len(feature.vertices))
    assert len(lines) == len(feature.vertices)
    again = [tuple(round(float(v) * 10**4) for v in line.split(": ")[1].split()) for line in lines]
    assert again == list(feature.vertices)


def test_expand_range_is_a_window():
    feature = collection(seed=2, count=1).features[0]
    window = expand(feature, 5, 8)
    assert [line.split(":")[0] for line in window] == ["5", "6", "7"]


@pytest.mark.parametrize("bounds", [(-1, 3), (3, 3), (4, 3), (0, 10_000)])
def test_expand_rejects_bad_ranges(bounds):
    feature = collection(seed=2, count=1).features[0]
    with pytest.raises(IndexError):
        expand(feature, *bounds)


def test_tag_detects_an_edited_vertex(doc):
    feature = doc.features[0]
    sk = build_skeleton(feature)
    moved = list(feature.vertices)
    moved[3] = (moved[3][0] + 1, moved[3][1])  # one grid unit, 1e-4
    edited = Feature(feature.fid, feature.kind, tuple(moved))
    assert edited.tag != feature.tag
    assert expand(feature, 0, 2, expected_tag=sk.tag)
    with pytest.raises(StaleSkeleton):
        expand(edited, 0, 2, expected_tag=sk.tag)


def test_document_tag_changes_with_any_feature(doc):
    edited = list(doc.features)
    first = edited[0]
    edited[0] = Feature(first.fid, first.kind, first.vertices[:-2] + (first.vertices[0],) * 2)
    assert Document(tuple(edited)).tag != doc.tag


def test_skeleton_is_much_smaller_than_raw():
    doc = collection(seed=5, count=14)
    raw = len(to_geojson(doc).encode("utf-8"))
    skeleton = len(render_document(doc, "demo.geojson").encode("utf-8"))
    assert skeleton < raw / 4
