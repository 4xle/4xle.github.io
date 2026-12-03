"""Word properties: prefix containment, proximity, direction, curve order."""

import math
import random

import pytest

from spatialskel.word import (
    DEPTH,
    DIRECTION,
    SPAN,
    Word,
    cell_diagonal,
    encode,
    parse_word,
    quantise,
    sign,
    to_float,
)


def random_point(rng: random.Random) -> tuple[int, int]:
    return rng.randrange(SPAN), rng.randrange(SPAN)


def test_text_round_trip():
    rng = random.Random(1)
    for _ in range(200):
        word = encode(*random_point(rng))
        assert parse_word(word.text) == word
        assert len(word.text) == 3 * DEPTH - 1


def test_known_encoding():
    # x = 421_708, y = 170_833 (units): digits interleave into yx pairs, north digit first.
    assert encode(421_708, 170_833).text == "14.72.01.87.30.38"


def test_parse_rejects_malformed_text():
    for bad in ("", "1", "123", "12.3", "ab.cd", "12.34."):
        assert parse_word(bad) is None
    assert parse_word("~") == Word(())


def test_quantise_domain_edges():
    assert quantise(0.0) == 0
    assert quantise(99.9999) == SPAN - 1
    assert quantise(100.0) is None
    assert quantise(-0.0001) is None
    assert to_float(quantise(42.1734)) == pytest.approx(42.1734)


def test_encode_rejects_out_of_range():
    with pytest.raises(ValueError):
        encode(SPAN, 0)


def test_prefix_means_containment_both_ways():
    """A point's word has a prefix exactly when the point lies in that prefix's cell."""
    rng = random.Random(2)
    for _ in range(300):
        x, y = random_point(rng)
        word = encode(x, y)
        depth = rng.randint(1, DEPTH)
        cell = word.truncate(depth)
        x0, y0, x1, y1 = cell.rect()
        assert x0 <= x < x1 and y0 <= y < y1
        ox, oy = random_point(rng)
        inside = x0 <= ox < x1 and y0 <= oy < y1
        assert cell.is_prefix_of(encode(ox, oy)) == inside


def test_cell_rect_sizes_shrink_by_ten():
    word = encode(123_456, 654_321)
    sizes = [word.truncate(d).rect()[2] - word.truncate(d).rect()[0] for d in range(1, DEPTH + 1)]
    assert sizes == [10**k for k in range(DEPTH - 1, -1, -1)]


def test_shared_prefix_bounds_distance():
    rng = random.Random(3)
    for _ in range(2000):
        a, b = random_point(rng), random_point(rng)
        if rng.random() < 0.8:  # bias towards close pairs so long prefixes occur
            b = (
                min(SPAN - 1, a[0] + rng.randrange(2000)),
                min(SPAN - 1, a[1] + rng.randrange(2000)),
            )
        k = encode(*a).shared_prefix(encode(*b))
        dist = math.dist(map(to_float, a), map(to_float, b))
        assert dist <= cell_diagonal(k) + 1e-9


def test_proximity_is_monotone_on_average():
    """Longer shared prefix, smaller mean distance (a statement about averages, not pairs)."""
    rng = random.Random(4)
    totals: dict[int, list[float]] = {}
    for _ in range(6000):
        a = random_point(rng)
        scale = 10 ** rng.randint(0, 5)
        b = (max(0, min(SPAN - 1, a[0] + rng.randint(-scale, scale))), a[1])
        k = encode(*a).shared_prefix(encode(*b))
        totals.setdefault(k, []).append(math.dist(map(to_float, a), map(to_float, b)))
    means = [sum(v) / len(v) for k, v in sorted(totals.items()) if len(v) >= 20]
    assert len(means) >= 3
    assert means == sorted(means, reverse=True)


def test_proximity_converse_fails_across_a_boundary():
    """Known limit: adjacent points straddling a top-level line share no prefix at all."""
    a, b = encode(499_999, 500_000), encode(500_000, 500_000)
    assert a.shared_prefix(b) == 0
    assert math.dist(map(to_float, (499_999, 0)), map(to_float, (500_000, 0))) < 0.001


@pytest.mark.parametrize(
    ("other", "expected"),
    [
        ((600_000, 500_000), "E"),
        ((400_000, 500_000), "W"),
        ((500_000, 600_000), "N"),
        ((500_000, 400_000), "S"),
        ((600_000, 600_000), "NE"),
        ((400_000, 600_000), "NW"),
        ((600_000, 400_000), "SE"),
        ((400_000, 400_000), "SW"),
    ],
)
def test_direction_lookup(other, expected):
    assert encode(500_000, 500_000).direction_to(encode(*other)) == expected


def test_direction_same_word():
    word = encode(10, 20)
    assert word.direction_to(word) == "same"


def test_direction_table_is_complete():
    assert set(DIRECTION) == {(dx, dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)}


def test_direction_resolved_axes_match_truth():
    """Every axis the first differing chunk resolves has the true sign; the rest is unresolved."""
    rng = random.Random(5)
    names = {name: signs for signs, name in DIRECTION.items()}
    for _ in range(2000):
        a, b = random_point(rng), random_point(rng)
        if rng.random() < 0.5:
            b = (a[0] + rng.randrange(-3000, 3000), a[1] + rng.randrange(-3000, 3000))
            b = (max(0, min(SPAN - 1, b[0])), max(0, min(SPAN - 1, b[1])))
        dx, dy = names[encode(*a).direction_to(encode(*b))]
        if dx:
            assert dx == sign(b[0] - a[0])
        if dy:
            assert dy == sign(b[1] - a[1])


def test_sorted_words_walk_a_curve():
    """Sorted neighbours are far closer than shuffled neighbours (Z-order locality)."""
    rng = random.Random(6)
    points = [random_point(rng) for _ in range(1500)]
    ordered = sorted(points, key=lambda p: encode(*p).sort_key)

    def mean_gap(seq):
        return sum(math.dist(p, q) for p, q in zip(seq, seq[1:])) / (len(seq) - 1)

    shuffled = points[:]
    rng.shuffle(shuffled)
    assert mean_gap(ordered) < 0.25 * mean_gap(shuffled)
