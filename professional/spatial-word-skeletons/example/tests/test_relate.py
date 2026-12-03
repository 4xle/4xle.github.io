"""Coarse relations, checked against shapely on generated pairs.

shapely is a test-only dependency. It supplies ground truth from the float vertices; the
skeleton side sees only integer cells.
"""

from shapely.geometry import LineString, Polygon

from spatialskel.geometry import Feature
from spatialskel.relate import cover_nesting, relate, resolved_axes
from spatialskel.skeleton import build_skeleton, parse_row, render_row
from spatialskel.synth import pair
from spatialskel.word import DIRECTION

PAIRS = 400


def to_shapely(feature: Feature):
    coords = feature.floats()
    return Polygon(coords) if feature.kind == "polygon" else LineString(coords)


def generated():
    for seed in range(PAIRS):
        a, b = pair(seed)
        yield a, b, to_shapely(a), to_shapely(b)


def test_generated_polygons_are_valid():
    for _, _, ga, gb in generated():
        assert ga.is_valid and gb.is_valid


def test_disjoint_verdict_is_never_wrong():
    """Soundness: a certified 'disjoint' pair never intersects in shapely."""
    certified = 0
    for a, b, ga, gb in generated():
        result = relate(build_skeleton(a), build_skeleton(b))
        if result.disjoint:
            certified += 1
            assert not ga.intersects(gb), (a.vertices[:2], b.vertices[:2])
    assert certified > 50  # the test actually exercised the claim


def test_disjoint_recall_is_useful_but_not_complete():
    truly_disjoint = certified = 0
    for a, b, ga, gb in generated():
        if ga.intersects(gb):
            continue
        truly_disjoint += 1
        certified += relate(build_skeleton(a), build_skeleton(b)).disjoint
    recall = certified / truly_disjoint
    assert 0.4 < recall < 1.0  # complete recall would mean the skeleton knew exact shapes


def test_intersecting_pairs_are_never_certified_disjoint():
    for a, b, ga, gb in generated():
        if ga.intersects(gb):
            assert not relate(build_skeleton(a), build_skeleton(b)).disjoint


def test_relations_from_text_match_relations_from_features():
    """The skeleton is self-contained: parsing the rows back gives the same answer."""
    for a, b, _, _ in list(generated())[:100]:
        sa, sb = build_skeleton(a), build_skeleton(b)
        again = relate(parse_row(render_row(sa)), parse_row(render_row(sb)))
        assert again == relate(sa, sb)


def test_direction_names_come_from_the_table():
    for a, b, _, _ in list(generated())[:100]:
        direction = relate(build_skeleton(a), build_skeleton(b)).direction
        assert direction in DIRECTION.values()
        assert resolved_axes(direction) in DIRECTION


def test_direction_resolved_axes_match_centre_geometry():
    """The sign on each resolved axis matches the real order of the two cell-box centres."""
    for a, b, _, _ in generated():
        sa, sb = build_skeleton(a), build_skeleton(b)
        dx, dy = resolved_axes(relate(sa, sb).direction)
        ca, cb = _centre(sa), _centre(sb)
        if dx:
            assert dx == (cb[0] > ca[0]) - (cb[0] < ca[0])
        if dy:
            assert dy == (cb[1] > ca[1]) - (cb[1] < ca[1])


def _centre(sk):
    rects = sk.rects()
    xs = [r[0] for r in rects] + [r[2] for r in rects]
    ys = [r[1] for r in rects] + [r[3] for r in rects]
    return (min(xs) + max(xs)) // 2, (min(ys) + max(ys)) // 2


def test_cover_nesting_is_only_a_containment_candidate():
    """Prefix nesting holds for many pairs where shapely says 'not contained'."""
    nested = truly_contains = 0
    for a, b, ga, gb in generated():
        if cover_nesting(build_skeleton(a), build_skeleton(b)) == "b_in_a_cover":
            nested += 1
            truly_contains += ga.contains(gb)
    assert nested > 0
    assert truly_contains < nested  # false-positive candidates exist


def test_known_limit_parallel_lines_share_cells_but_never_meet():
    """Known false positive: two close parallel lines occupy the same cells yet are disjoint."""
    a = Feature("A", "line", ((100_000, 100_000), (400_000, 400_000)))
    b = Feature("B", "line", ((100_000, 103_000), (400_000, 403_000)))
    assert not to_shapely(a).intersects(to_shapely(b))
    assert not relate(build_skeleton(a, levels=1), build_skeleton(b, levels=1)).disjoint


def test_far_apart_features_are_certified_disjoint_and_directed():
    a = Feature(
        "A", "polygon", ((10_000, 10_000), (50_000, 10_000), (50_000, 50_000), (10_000, 10_000))
    )
    b = Feature(
        "B",
        "polygon",
        ((800_000, 800_000), (850_000, 800_000), (850_000, 850_000), (800_000, 800_000)),
    )
    result = relate(build_skeleton(a), build_skeleton(b))
    assert result.disjoint
    assert result.direction == "NE"
