"""The explorer exporter: shape, determinism and the round trip the page relies on."""

from __future__ import annotations

import gzip
import json
import struct
from pathlib import Path
from typing import Any

import pytest
from conftest import SMALL
from grant_graph.synthetic import GeneratorConfig
from grant_graph.export_viz import RULE_STRUCT, export, pack_rule, render_rule

MAX_PAYLOAD_BYTES = 60_000_000
MAX_FILE_BYTES = 25_000_000


def _raw(out: Path, name: str) -> bytes:
    return gzip.decompress((out / f"{name}.gz").read_bytes())


def _meta(out: Path) -> dict[str, Any]:
    return json.loads((out / "meta.json").read_text(encoding="utf-8"))


def test_output_is_deterministic(tmp_path: Path) -> None:
    first, second = tmp_path / "a", tmp_path / "b"
    export(first, SMALL)
    export(second, SMALL)
    names = sorted(p.name for p in first.iterdir())
    assert names == sorted(p.name for p in second.iterdir())
    for name in names:
        assert (first / name).read_bytes() == (second / name).read_bytes(), name


def test_binary_sizes_match_counts(tmp_path: Path) -> None:
    export(tmp_path, SMALL)
    meta = _meta(tmp_path)
    nodes, edges = meta["counts"]["nodes"], meta["counts"]["edges"]
    assert len(_raw(tmp_path, "node_types.bin")) == nodes
    assert len(_raw(tmp_path, "positions.bin")) == nodes * 4
    assert len(_raw(tmp_path, "edges.bin")) == edges * 8
    assert meta["synthetic"] is True
    for name, size in meta["files"].items():
        assert len(_raw(tmp_path, name)) == size["raw"]
        assert (tmp_path / f"{name}.gz").stat().st_size == size["gz"]


def test_edges_reference_real_nodes(tmp_path: Path) -> None:
    export(tmp_path, SMALL)
    nodes = _meta(tmp_path)["counts"]["nodes"]
    raw = _raw(tmp_path, "edges.bin")
    ends = struct.unpack(f"<{len(raw) // 4}I", raw)
    assert max(ends) < nodes


def _calls(walk: dict[str, Any]) -> list[dict[str, Any]]:
    return [e for e in walk["events"] if e["type"] == "tool_call"]


def test_walks_respect_their_cap_and_one_ends_in_synthesis(tmp_path: Path) -> None:
    export(tmp_path, SMALL)
    meta = _meta(tmp_path)
    assert meta["iteration_cap"] == 14
    for walk in meta["walks"]:
        assert len(_calls(walk)) <= walk["iteration_cap"]
        assert walk["events"][-1]["type"] == "answer"
    forced = [w for w in meta["walks"] if w["stop_reason"] == "budget_exhausted"]
    assert forced and len(_calls(forced[0])) == forced[0]["iteration_cap"]


def test_walk_events_are_typed_and_reference_real_nodes(tmp_path: Path) -> None:
    export(tmp_path, SMALL)
    meta = _meta(tmp_path)
    nodes = meta["counts"]["nodes"]
    seen: set[str] = set()
    for walk in meta["walks"]:
        assert walk["events"][0]["type"] == "decompose"
        for e in walk["events"]:
            seen.add(e["type"])
            for n in e.get("nodes", []) + e.get("cited_nodes", []):
                assert 0 <= n < nodes
    assert seen == {"decompose", "phase", "thought", "tool_call", "tool_result", "context", "answer"}


def test_tour_walk_visits_every_spine_kind(tmp_path: Path) -> None:
    export(tmp_path, SMALL)
    meta = _meta(tmp_path)
    tour = meta["walks"][2]
    tools = {e["tool"] for e in _calls(tour)}
    assert {"get_listing_documents", "get_sections", "get_document_graph", "get_listing_claims",
            "get_practice_canonical", "find_stackability"} <= tools
    starts = {t["key"]: t["start"] for t in meta["types"]}
    counts = {t["key"]: t["count"] for t in meta["types"]}
    touched = {n for e in tour["events"] for n in e.get("nodes", [])}
    for key in ("document", "section", "rule", "practice", "funding_program", "listing"):
        assert any(starts[key] <= n < starts[key] + counts[key] for n in touched), key


def test_grounded_rules_can_be_traced_through_the_edge_files(tmp_path: Path) -> None:
    export(tmp_path, SMALL)
    meta = _meta(tmp_path)
    rels = meta["vocab"]["relations"]
    grounded = rels.index("grounded_in")
    raw = _raw(tmp_path, "edges.bin")
    ends = struct.unpack(f"<{len(raw) // 4}I", raw)
    kinds = _raw(tmp_path, "edge_rels.bin")
    assert len(kinds) == meta["counts"]["edges"]
    starts = {t["key"]: t["start"] for t in meta["types"]}
    pairs = [(ends[2 * i], ends[2 * i + 1]) for i, r in enumerate(kinds) if r == grounded]
    assert pairs
    for rule, section in pairs:
        assert starts["rule"] <= rule < starts["document"] or rule >= starts["rule"]
        assert starts["section"] <= section < starts["region"]
    assert "{heading}" in meta["vocab"]["quote_template"]


@pytest.mark.parametrize(
    "text",
    [
        "headcount at least 5",
        "turnover_k at most 900",
        "years_trading between 2 and 10",
        "region is one of north, south",
        "sector is one of trees, wildlife",
        "registered_charity is yes",
        "region is not east or west",
    ],
)
def test_rule_text_round_trips(text: str) -> None:
    kind, attribute, a, b = RULE_STRUCT.unpack(pack_rule(text))
    assert render_rule(kind, attribute, a, b) == text


def test_unparseable_rule_is_refused() -> None:
    with pytest.raises(ValueError, match="unrecognised"):
        pack_rule("applicant must enjoy trees")


@pytest.mark.scale
def test_full_size_payload_is_within_budget(tmp_path: Path) -> None:
    sizes = export(tmp_path, GeneratorConfig.production())
    assert sum(sizes.values()) < MAX_PAYLOAD_BYTES
    assert max(sizes.values()) < MAX_FILE_BYTES
