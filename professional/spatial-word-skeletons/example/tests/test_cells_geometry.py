"""Exact integer cell geometry, and the parsers' willingness to say 'not mine'."""

import pytest

from spatialskel.cells import (
    boundary_cells,
    point_in_ring,
    rects_intersect,
    segment_hits_rect,
    segments_intersect,
)
from spatialskel.geometry import (
    Feature,
    feature_from_json_text,
    feature_from_wkt,
    parse_geojson_collection,
    to_geojson,
)
from spatialskel.synth import collection
from spatialskel.word import UNITS_PER_DEGREE as U


def test_segment_intersections():
    assert segments_intersect((0, 0), (10, 10), (0, 10), (10, 0))
    assert not segments_intersect((0, 0), (1, 1), (2, 2), (3, 3))  # collinear, apart
    assert segments_intersect((0, 0), (5, 5), (5, 5), (9, 0))  # shared endpoint
    assert not segments_intersect((0, 0), (10, 0), (0, 1), (10, 1))


def test_segment_rect_touching_counts():
    rect = (10, 10, 20, 20)
    assert segment_hits_rect((0, 15), (10, 15), rect)  # touches the left edge
    assert segment_hits_rect((0, 0), (30, 30), rect)  # passes through the corner
    assert not segment_hits_rect((0, 0), (9, 30), rect)
    assert segment_hits_rect((12, 12), (13, 13), rect)  # wholly inside


def test_rects_intersect_closed():
    assert rects_intersect((0, 0, 10, 10), (10, 0, 20, 10))  # shared edge
    assert not rects_intersect((0, 0, 10, 10), (11, 0, 20, 10))


def test_point_in_ring_even_odd():
    ring = ((0, 0), (10, 0), (10, 10), (0, 10), (0, 0))
    assert point_in_ring(10, 10, ring)  # (5, 5) in doubled units
    assert not point_in_ring(30, 10, ring)


def test_boundary_cells_follow_a_diagonal():
    cells = boundary_cells(((0, 0), (3 * 10**5, 3 * 10**5)), depth=1)
    assert cells[0] == (0, 0)
    assert cells[-1] == (3, 3)
    assert len(cells) == len(set(cells))


def test_collection_round_trips_through_geojson_text():
    doc = collection(seed=7, count=5)
    again = parse_geojson_collection(to_geojson(doc))
    assert again == doc


def test_geojson_geometry_and_feature_forms():
    ring = [[1.0, 1.0], [2.0, 1.0], [2.0, 2.0], [1.0, 2.0], [1.0, 1.0]]
    geometry = '{"type":"Polygon","coordinates":[%s]}' % str(ring)
    assert feature_from_json_text("G", geometry).kind == "polygon"
    wrapped = '{"type":"Feature","geometry":%s}' % geometry
    assert feature_from_json_text("G", wrapped).kind == "polygon"


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        "[1, 2]",
        '{"type":"Polygon","coordinates":[[[1,1],[2,1],[2,2],[1,1]],[[1,1],[2,1],[2,2],[1,1]]]}',
        '{"type":"MultiPoint","coordinates":[[1,1]]}',
        '{"type":"Point","coordinates":[150,1]}',  # outside the 0..100 domain
        '{"type":"Point","coordinates":["a",1]}',
        '{"type":"Polygon","coordinates":[[[1,1],[2,1],[2,2],[1,2]]]}',  # not closed
    ],
)
def test_json_geometry_rejections(text):
    assert feature_from_json_text("G", text) is None


def test_wkt_forms():
    point = feature_from_wkt("G", "POINT (10 20)")
    assert point == Feature("G", "point", ((10 * U, 20 * U),))
    line = feature_from_wkt("G", "LINESTRING(1 1, 2 2, 3 1)")
    assert line is not None and len(line.vertices) == 3
    poly = feature_from_wkt("G", "SRID=4326;POLYGON((1 1,2 1,2 2,1 1))")
    assert poly is not None and poly.kind == "polygon"


@pytest.mark.parametrize(
    "text",
    [
        "POLYGONAL features",
        "POINT (a b)",
        "POLYGON((1 1,2 1,2 2))",
        "MULTIPOLYGON(((1 1,2 1,2 2,1 1)))",
    ],
)
def test_wkt_rejections(text):
    assert feature_from_wkt("G", text) is None


def test_collection_with_one_bad_feature_is_refused_whole():
    text = (
        '{"type":"FeatureCollection","features":['
        '{"type":"Feature","geometry":{"type":"Point","coordinates":[1,1]}},'
        '{"type":"Feature","geometry":{"type":"MultiPoint","coordinates":[[1,1]]}}]}'
    )
    assert parse_geojson_collection(text) is None
