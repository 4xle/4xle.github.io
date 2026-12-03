"""The real entry point, run as a subprocess, plus the exit-code contract."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from spatialskel.geometry import to_geojson
from spatialskel.synth import collection


def run(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "spatialskel", *args],
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


@pytest.fixture
def geo(tmp_path: Path) -> Path:
    path = tmp_path / "shapes.geojson"
    path.write_text(to_geojson(collection(seed=9, count=10)), encoding="utf-8")
    return path


def test_skeleton_prints_header_legend_and_rows(geo):
    done = run("skeleton", str(geo))
    lines = done.stdout.splitlines()
    assert done.returncode == 0
    assert lines[0].startswith("# skeleton of shapes.geojson: 10 features")
    assert len([ln for ln in lines if ln.startswith("F")]) == 10


def test_expand_and_stale_tag(geo):
    skeleton = run("skeleton", str(geo)).stdout
    row = next(ln for ln in skeleton.splitlines() if ln.startswith("F2 "))
    tag = row.rsplit("#", 1)[1]
    good = run("expand", str(geo), "F2", "0..3", "--tag", tag)
    assert good.returncode == 0 and len(good.stdout.splitlines()) == 3
    stale = run("expand", str(geo), "F2", "0..3", "--tag", "0000")
    assert stale.returncode == 1 and "does not match" in stale.stderr


def test_usage_and_failure_codes(geo, tmp_path):
    assert run("expand", str(geo), "F2", "nope").returncode == 2
    assert run("expand", str(geo), "F99", "0..3").returncode == 1
    assert run("skeleton", str(tmp_path / "absent.geojson")).returncode == 1
    assert run("rel", str(geo), "F1", "F99").returncode == 1


def test_rel_prints_one_line(geo):
    done = run("rel", str(geo), "F1", "F2")
    assert done.returncode == 0 and done.stdout.startswith("F1 -> F2: ")


def test_hook_rewrites_a_large_read_and_always_exits_zero(geo, tmp_path):
    payload = {"tool_name": "Read", "tool_input": {"file_path": str(geo)}}
    cache = str(tmp_path / "cache")
    done = run("hook", "--max-bytes", "100", "--cache-dir", cache, stdin=json.dumps(payload))
    reply = json.loads(done.stdout)
    assert done.returncode == 0
    assert reply["hookSpecificOutput"]["updatedInput"]["file_path"].startswith(cache)
    for junk in ("", "not json", "[1]", '{"tool_name": 3}'):
        broken = run("hook", stdin=junk)
        assert broken.returncode == 0 and broken.stdout == ""


def test_proxy_runs_a_command_and_filters_only_geometry(tmp_path):
    big = Path(tmp_path / "big.json")
    feature = collection(seed=1, count=1).features[0]
    ring = [[x / 10**4, y / 10**4] for x, y in feature.vertices]
    big.write_text(json.dumps({"type": "Polygon", "coordinates": [ring]}), encoding="utf-8")
    done = run("proxy", "--", "cat", str(big))
    assert done.returncode == 0 and done.stdout.startswith("<geometry G poly")
    plain = tmp_path / "plain.txt"
    plain.write_text("area\n12.5\n", encoding="utf-8")
    assert run("proxy", "--", "cat", str(plain)).stdout == "area\n12.5\n"
    assert run("proxy").returncode == 2
