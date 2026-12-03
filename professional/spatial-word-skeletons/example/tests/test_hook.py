"""Hook rewrite rules, with the file sizes and renderer injected."""

import json
from pathlib import Path

import pytest

from spatialskel.geometry import to_geojson
from spatialskel.hook import CachedRenderer, DiskSizes, process, rewrite_command
from spatialskel.synth import collection

LIMIT = 1_000


class FakeSizes:
    def __init__(self, sizes: dict[str, int]) -> None:
        self.sizes = sizes

    def size(self, path: Path) -> int | None:
        return self.sizes.get(str(path))


class FakeRenderer:
    def __init__(self) -> None:
        self.asked: list[str] = []

    def skeleton_path(self, path: Path) -> Path | None:
        self.asked.append(str(path))
        return Path("/cache") / f"{path.stem}.skl"


SIZES = FakeSizes({"big.geojson": 50_000, "small.geojson": 200, "notes.txt": 50_000})


def read_payload(path: str, **extra) -> dict:
    return {"tool_name": "Read", "tool_input": {"file_path": path, **extra}}


def bash_payload(command: str) -> dict:
    return {"tool_name": "Bash", "tool_input": {"command": command}}


def test_large_geo_read_is_redirected():
    renderer = FakeRenderer()
    reply = process(read_payload("big.geojson", offset=5, limit=10), SIZES, renderer, LIMIT)
    updated = reply["hookSpecificOutput"]["updatedInput"]
    assert updated == {"file_path": "/cache/big.skl"}  # stale offset and limit dropped
    assert reply["hookSpecificOutput"]["permissionDecision"] == "allow"


@pytest.mark.parametrize("path", ["small.geojson", "notes.txt", "missing.geojson"])
def test_small_non_geo_and_missing_reads_pass_through(path):
    renderer = FakeRenderer()
    assert process(read_payload(path), SIZES, renderer, LIMIT) is None
    assert renderer.asked == []


def test_renderer_failure_passes_through():
    class Failing:
        def skeleton_path(self, path):
            return None

    assert process(read_payload("big.geojson"), SIZES, Failing(), LIMIT) is None


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("cat big.geojson", "spatialskel skeleton big.geojson"),
        ("head -n 20 big.geojson", "spatialskel skeleton big.geojson"),
        ("tail big.geojson", "spatialskel skeleton big.geojson"),
        ("jq '.features[0]' big.geojson", "spatialskel skeleton big.geojson"),
        ("cat 'big.geojson'", "spatialskel skeleton big.geojson"),
    ],
)
def test_single_dump_of_a_large_file_is_rewritten(command, expected):
    assert rewrite_command(command, SIZES, LIMIT) == expected


@pytest.mark.parametrize(
    "command",
    [
        "cat small.geojson",  # small file stays raw
        "cat notes.txt",  # not a geo file
        "cat big.geojson > out.txt",  # redirect
        "cat big.geojson | wc -c",  # pipe
        "cat big.geojson && echo done",  # compound
        "cat big.geojson; ls",  # compound
        "cat $(echo big.geojson)",  # substitution
        "cat `echo big.geojson`",  # substitution
        "cat <<EOF",  # here-doc
        "ls big.geojson",  # not a dump command
        "cat other.txt big.geojson",  # would hide a second file
        "cat 'unbalanced big.geojson",  # cannot be tokenised
        "grep id big.geojson",
        "",
    ],
)
def test_other_commands_pass_through_untouched(command):
    assert rewrite_command(command, SIZES, LIMIT) is None
    assert process(bash_payload(command), SIZES, FakeRenderer(), LIMIT) is None


def test_bash_reply_shape_keeps_other_input_fields():
    payload = {"tool_name": "Bash", "tool_input": {"command": "cat big.geojson", "timeout": 5}}
    reply = process(payload, SIZES, FakeRenderer(), LIMIT)
    assert reply["hookSpecificOutput"]["updatedInput"] == {
        "command": "spatialskel skeleton big.geojson",
        "timeout": 5,
    }


@pytest.mark.parametrize(
    "payload",
    [
        None,
        [],
        "x",
        {},
        {"tool_name": "Read"},
        {"tool_name": "Write", "tool_input": {}},
        {"tool_name": "Read", "tool_input": {"file_path": 5}},
        {"tool_name": "Bash", "tool_input": {"command": 5}},
    ],
)
def test_malformed_payloads_never_raise(payload):
    assert process(payload, SIZES, FakeRenderer(), LIMIT) is None


def test_real_files_end_to_end(tmp_path):
    big = tmp_path / "areas.geojson"
    big.write_text(to_geojson(collection(seed=3, count=20)), encoding="utf-8")
    cache = tmp_path / "cache"
    reply = process(read_payload(str(big)), DiskSizes(), CachedRenderer(cache), LIMIT)
    target = Path(reply["hookSpecificOutput"]["updatedInput"]["file_path"])
    text = target.read_text(encoding="utf-8")
    assert text.startswith("# skeleton of areas.geojson")
    assert target.stat().st_size < big.stat().st_size / 4
    assert json.dumps(reply)  # serialisable as the hook's stdout
