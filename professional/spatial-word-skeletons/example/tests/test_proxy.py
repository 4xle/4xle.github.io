"""Proxy: replace only a runtime-parsed geometry over the threshold; keep the rest byte-identical."""

import json
import random

import pytest

from spatialskel.proxy import filter_text, parse_payload, run_proxied, summarise
from spatialskel.synth import blob


def big_polygon_json() -> str:
    feature = blob("G", random.Random(1), 40, 40, 5, 60)
    ring = [[x / 10**4, y / 10**4] for x, y in feature.vertices]
    return json.dumps({"type": "Polygon", "coordinates": [ring]}, separators=(",", ":"))


def big_polygon_wkt() -> str:
    feature = blob("G", random.Random(2), 40, 40, 5, 60)
    pairs = ", ".join(f"{x / 10**4} {y / 10**4}" for x, y in feature.vertices)
    return f"SRID=4326;POLYGON(({pairs}))"


SMALL_POLYGON = '{"type":"Polygon","coordinates":[[[1,1],[2,1],[2,2],[1,1]]]}'


def test_large_geojson_is_replaced():
    value = big_polygon_json()
    assert len(value) > 256
    out, count = filter_text(value + "\n")
    assert count == 1 and out.startswith("<geometry G poly n=61") and len(out) < 300


def test_large_ewkt_is_replaced():
    out, count = filter_text(big_polygon_wkt())
    assert count == 1 and out.startswith("<geometry ")


def test_small_geometry_is_kept():
    assert filter_text(SMALL_POLYGON) == (SMALL_POLYGON, 0)


@pytest.mark.parametrize(
    "text",
    [
        "42\n",
        "1234.5678\n",
        "t\n",
        "count\n-----\n  17\n(1 row)\n",
        "area_m2\n1.2345e6\n",
        "POLYGONAL features were reviewed " + "x" * 400 + "\n",
        '{"note":"' + "y" * 400 + '"}\n',  # JSON, but not a geometry
        '{"type":"FeatureCollection","features":[]}' + " " * 300 + "\n",
        "a|b|c\n1|2|3\n",
        "\n\n",
        "no trailing newline",
        "windows line\r\n",
    ],
)
def test_scalars_and_prose_pass_through_byte_identical(text):
    assert filter_text(text) == (text, 0)


def test_geometry_inside_table_cells_is_replaced_and_the_rest_preserved():
    geom = big_polygon_json()
    table = f"id | area | geom\n7 | 12.5 |  {geom}  \n8 | 3.0 | {SMALL_POLYGON}\n"
    out, count = filter_text(table)
    lines = out.splitlines()
    assert count == 1
    assert lines[0] == "id | area | geom"
    assert lines[1].startswith("7 | 12.5 |  <geometry ") and lines[1].endswith(">  ")
    assert lines[2] == f"8 | 3.0 | {SMALL_POLYGON}"


def test_tab_separated_output():
    geom = big_polygon_wkt()
    out, count = filter_text(f"7\t12.5\t{geom}\n")
    assert count == 1 and out.startswith("7\t12.5\t<geometry ")


def test_an_alias_cannot_fool_it():
    """The proxy never sees SQL: a scalar aliased 'geom' is still a scalar."""
    text = "geom\n12345.678\n"
    assert filter_text(text) == (text, 0)
    assert parse_payload("12345.678") is None


def test_unrepresentable_geometry_fails_closed():
    out_of_domain = '{"type":"Polygon","coordinates":[[[500,500],[600,500],[600,600],[500,500]]]}'
    padded = out_of_domain[:-2] + " " * 300 + "]]}"
    assert summarise(padded) is None
    multi = '{"type":"MultiPoint","coordinates":[' + ",".join(["[1,1]"] * 80) + "]}"
    assert summarise(multi) is None


def test_threshold_is_a_parameter():
    assert summarise(SMALL_POLYGON, threshold=10) is not None
    assert summarise(SMALL_POLYGON, threshold=1000) is None


class FakeRunner:
    def __init__(self, code: int, out: str) -> None:
        self.code, self.out, self.seen = code, out, None

    def run(self, argv):
        self.seen = argv
        return self.code, self.out


def test_run_proxied_filters_stdout_and_keeps_the_exit_code():
    runner = FakeRunner(3, big_polygon_json() + "\n")
    code, out = run_proxied(["db", "--query", "anything"], runner)
    assert code == 3 and out.startswith("<geometry ")
    assert runner.seen == ["db", "--query", "anything"]  # the command itself is untouched
