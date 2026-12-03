"""Serialise the synthetic graph and two recorded agent walks for the browser explorer.

uv run grant-graph-export-viz            # writes assets/animations/graph-agent-eligibility/explorer/
uv run grant-graph-export-viz --out DIR  # or anywhere else

Output is deterministic: the graph comes from the seeded generator, the starting
layout from a seeded ``random.Random`` and the walks from the scripted
``RulePolicy``. Same config, same bytes. Everything is synthetic.

Files written (all little-endian, nodes numbered by kind then insertion order).
Every ``.bin`` is written gzip-compressed as ``.bin.gz`` (mtime 0, so the bytes are
reproducible); the page streams and inflates them with DecompressionStream:

    meta.json              counts, node-type ranges, name tables, applicant profile, walks (typed event lists)
    node_types.bin         uint8  per node: index into meta["types"]
    positions.bin          uint16 x, y per node: precomputed wheel layout (see seed_layout), 0..65535
    doc_sections.bin       uint16 per listing: its own section count (the page rebuilds section ids from it)
    edges.bin              uint32 source, target per edge (node numbers)
    rules.bin              8 bytes per rule node (uint8 kind, uint8 attribute, uint16 a, uint32 b); the page rebuilds the text
    rule_verdicts.bin      uint8 per rule node: 0 pass, 1 fail, 2 unknown (no value), 3 unknown (other)
    listings.bin           9 bytes per listing (uint8 region mask, uint32 theme mask, uint16 amount, uint8 year offset, uint8 form)
    listing_verdicts.bin   uint8 per listing: 0 pass, 1 fail, 2 unknown (strong Kleene AND of its rules)
    sections.bin           uint8 per section node: index into meta["headings"]
    edge_rels.bin          uint8 per edge: index into meta["relations"] (the page finds grounded_in edges here)

The verdicts are computed by the example's own scorer against the example applicant
profile, not re-implemented in the browser.
"""

from __future__ import annotations

import argparse
import dataclasses
import gzip
import json
import math
import random
import re
import struct
import sys
from array import array
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from grant_graph.agent import DEFAULT_MAX_ITERATIONS, Agent
from grant_graph.events import Answer, CallEvent, Event, ResultEvent, to_dict
from grant_graph.constraints import Constraint, Verdict, score
from grant_graph.demo import PROFILE, QUESTION
from grant_graph.eligibility import assess
from grant_graph.graph import Direction, Graph, Kind, Rel
from grant_graph.policy import RulePolicy
from grant_graph.synthetic import (
    ATTRS_FLAG,
    ATTRS_NUM,
    FORMS,
    HEADINGS,
    QUOTE_TEMPLATE,
    REGIONS,
    THEMES,
    GeneratorConfig,
    generate,
)

KIND_ORDER: tuple[Kind, ...] = (
    Kind.SECTION,  # the bulk of the graph first, shared canonical sections leading
    Kind.DOCUMENT,
    Kind.LISTING,
    Kind.RULE,
    Kind.PRACTICE,
    Kind.FUNDING_PROGRAM,
    Kind.REGION,
)
LABELS = {
    Kind.LISTING: "Listing",
    Kind.PRACTICE: "Practice",
    Kind.FUNDING_PROGRAM: "Funding programme",
    Kind.RULE: "Rule",
    Kind.SECTION: "Section",
    Kind.REGION: "Region",
    Kind.DOCUMENT: "Document",
}
ID_WIDTH = {
    Kind.LISTING: 5,
    Kind.PRACTICE: 4,
    Kind.FUNDING_PROGRAM: 4,
    Kind.RULE: 6,
    Kind.SECTION: 0,  # section ids are section:<doc>:<ordinal> or section:shared:<k>, built in the page
    Kind.REGION: 0,  # region ids are region:<name>, built in the page
    Kind.DOCUMENT: 5,
}
SCHEMA = 3
EXPLORE_CAP = 40  # the tour uses every tool, so it needs a bigger budget than the default cap

RULE_CODES = {"pass": 0, "fail": 1, "unknown_missing": 2, "unknown_other": 3}
LISTING_CODES = {Verdict.PASS: 0, Verdict.FAIL: 1, Verdict.UNKNOWN: 2}


def default_out_dir() -> Path:
    """<repo>/assets/animations/graph-agent-eligibility/explorer, found relative to this file."""
    repo = Path(__file__).resolve().parents[5]
    return repo / "assets" / "animations" / "graph-agent-eligibility" / "explorer"


# --- compact rule and listing records ---------------------------------------

ATTRIBUTES: tuple[str, ...] = (*ATTRS_NUM, *ATTRS_FLAG, "region", "sector")
RULE_KINDS = ("min", "max", "range", "region_in", "flag", "sector_in", "region_not_in")
YEAR_BASE = 2020
RULE_STRUCT = struct.Struct("<BBHI")
LISTING_STRUCT = struct.Struct("<BIHBB")

_RULE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("min", re.compile(r"^(\w+) at least (\d+)$")),
    ("max", re.compile(r"^(\w+) at most (\d+)$")),
    ("range", re.compile(r"^(\w+) between (\d+) and (\d+)$")),
    ("region_in", re.compile(r"^region is one of (.+)$")),
    ("sector_in", re.compile(r"^sector is one of (.+)$")),
    ("flag", re.compile(r"^(\w+) is (yes|no)$")),
    ("region_not_in", re.compile(r"^region is not (.+)$")),
)


def _mask(names: Sequence[str], vocabulary: Sequence[str]) -> int:
    return sum(1 << vocabulary.index(n) for n in names)


def _names(mask: int, vocabulary: Sequence[str]) -> list[str]:
    return sorted(v for i, v in enumerate(vocabulary) if mask >> i & 1)


def render_rule(kind: int, attribute: int, a: int, b: int) -> str:
    """Rebuild a rule's text from its compact record. The browser mirrors this."""
    attr = ATTRIBUTES[attribute]
    match RULE_KINDS[kind]:
        case "min":
            return f"{attr} at least {a}"
        case "max":
            return f"{attr} at most {a}"
        case "range":
            return f"{attr} between {a} and {b}"
        case "region_in":
            return f"region is one of {', '.join(_names(b, REGIONS))}"
        case "sector_in":
            return f"sector is one of {', '.join(_names(b, THEMES))}"
        case "flag":
            return f"{attr} is {'yes' if a else 'no'}"
        case _:
            return f"region is not {' or '.join(_names(b, REGIONS))}"


def pack_rule(text: str) -> bytes:
    """Parse a generated rule text into a record, and refuse any text that does not round-trip."""
    for kind_name, pattern in _RULE_PATTERNS:
        if m := pattern.match(text):
            groups = m.groups()
            kind = RULE_KINDS.index(kind_name)
            match kind_name:
                case "min" | "max":
                    attribute, a, b = ATTRIBUTES.index(groups[0]), int(groups[1]), 0
                case "range":
                    attribute, a, b = ATTRIBUTES.index(groups[0]), int(groups[1]), int(groups[2])
                case "region_in":
                    attribute, a, b = ATTRIBUTES.index("region"), 0, _mask(groups[0].split(", "), REGIONS)
                case "sector_in":
                    attribute, a, b = ATTRIBUTES.index("sector"), 0, _mask(groups[0].split(", "), THEMES)
                case "flag":
                    attribute, a, b = ATTRIBUTES.index(groups[0]), int(groups[1] == "yes"), 0
                case _:
                    attribute, a, b = ATTRIBUTES.index("region"), 0, _mask(groups[0].split(" or "), REGIONS)
            if render_rule(kind, attribute, a, b) != text:
                raise ValueError(f"rule text does not round-trip: {text!r}")
            return RULE_STRUCT.pack(kind, attribute, a, b)
    raise ValueError(f"unrecognised rule text: {text!r}")


def render_listing_name(number: int, theme_mask: int, form: int) -> str:
    return f"{_names(theme_mask, THEMES)[0].title()} {FORMS[form]} grant {number:05d}"


def pack_listing(number: int, name: str, attrs: Mapping[str, Any]) -> bytes:
    form = next(i for i, f in enumerate(FORMS) if f" {f} grant " in name)
    theme_mask = _mask(attrs["tags"], THEMES)
    if render_listing_name(number, theme_mask, form) != name:
        raise ValueError(f"listing name does not round-trip: {name!r}")
    year = attrs["year"] - YEAR_BASE
    return LISTING_STRUCT.pack(_mask(attrs["regions"], REGIONS), theme_mask, attrs["amount"], year, form)


# --- node numbering ----------------------------------------------------------


def node_order(graph: Graph) -> list[str]:
    return [n.id for kind in KIND_ORDER for n in graph.nodes_of(kind)]


def _le(values: array) -> bytes:
    if sys.byteorder == "big":
        values = array(values.typecode, values)
        values.byteswap()
    return values.tobytes()


# --- precomputed layout ------------------------------------------------------

GOLDEN = math.pi * (3 - math.sqrt(5))  # golden angle, radians
R_CORE, R_FIELD, R_PRACTICE = 0.26, 0.96, 1.1


def seed_layout(graph: Graph, order: Sequence[str], seed: int) -> list[tuple[float, float]]:
    """A deterministic, precomputed layout, so the browser never has to run a force simulation.

    Hub-and-spoke, drawn as a wheel. Regions sit near the centre, one per spoke,
    and each owns an annular wedge. Every listing takes a quasi-random spot in
    the wedge of its first region (a golden-angle spread, so the wedge fills
    evenly), its document sits on it, and its own sections form a small sunflower
    spiral around it. Rules sit beside the section they were read from. The shared
    canonical sections form a ring between the regions and the wedges (that is
    where the cross-links between documents run), funding programmes a ring
    inside them, and practices an outer ring.
    """
    rng = random.Random(f"layout:{seed}")
    rnd = rng.random
    index = {nid: i for i, nid in enumerate(order)}
    pos: list[tuple[float, float]] = [(0.0, 0.0)] * len(order)

    def ring(nodes: Sequence[Any], radius: float, jitter: float = 0.0, phase: float = 0.0) -> None:
        for k, n in enumerate(nodes):
            a = phase + 2 * math.pi * k / max(1, len(nodes))
            r = radius + (rnd() - 0.5) * jitter
            pos[index[n.id]] = (r * math.cos(a), r * math.sin(a))

    regions = REGIONS
    spoke = 2 * math.pi / len(regions)
    ring(graph.nodes_of(Kind.REGION), 0.1)
    ring(graph.nodes_of(Kind.FUNDING_PROGRAM), 0.18, 0.03)
    ring(graph.nodes_of(Kind.PRACTICE), R_PRACTICE, 0.08)
    shared = [n for n in graph.nodes_of(Kind.SECTION) if n.attrs.get("shared")]
    ring(shared, 0.22, 0.03)

    listings = graph.nodes_of(Kind.LISTING)
    members: dict[str, list[str]] = {r: [] for r in regions}
    for n in listings:
        members[n.attrs["regions"][0]].append(n.id)
    cell = 0.0
    for r_i, region in enumerate(regions):
        ids = members[region]
        centre = r_i * spoke
        for m, lid in enumerate(ids):
            t = (m + 0.5) / len(ids)
            r = math.sqrt(R_CORE**2 + t * (R_FIELD**2 - R_CORE**2))
            a = centre + (((m * 0.6180339887) % 1.0) - 0.5) * spoke * 0.94
            x, y = r * math.cos(a), r * math.sin(a)
            pos[index[lid]] = (x, y)
        cell = max(cell, math.sqrt(math.pi * (R_FIELD**2 - R_CORE**2) / len(regions) / max(1, len(ids)) / math.pi))
    cell *= 0.82

    for n in listings:
        lx, ly = pos[index[n.id]]
        for did in graph.ids(n.id, Rel.DOCUMENTED_IN):
            pos[index[did]] = (lx + (rnd() - 0.5) * cell * 0.1, ly + (rnd() - 0.5) * cell * 0.1)
            own = [s for s in graph.ids(did, Rel.IN_DOCUMENT, Direction.IN) if not s.startswith("section:shared:")]
            for j, sid in enumerate(own):
                rad = cell * math.sqrt((j + 1) / (len(own) + 1))
                pos[index[sid]] = (lx + rad * math.cos(j * GOLDEN), ly + rad * math.sin(j * GOLDEN))

    for rule in graph.nodes_of(Kind.RULE):
        grounded = graph.ids(rule.id, Rel.GROUNDED_IN)
        match grounded:
            case [sid, *_]:
                bx, by = pos[index[sid]]
                pos[index[rule.id]] = (bx + (rnd() - 0.5) * cell * 0.12, by + (rnd() - 0.5) * cell * 0.12)
            case _:
                holders = graph.ids(rule.id, Rel.REQUIRES, Direction.IN)
                match holders:
                    case [only]:
                        bx, by = pos[index[only]]
                        pos[index[rule.id]] = (bx + (rnd() - 0.5) * cell * 0.3, by + (rnd() - 0.5) * cell * 0.3)
                    case _:  # a standard rule many nodes require: a hub on its own ring
                        k = rnd() * 2 * math.pi
                        r = 0.3 + rnd() * 0.04
                        pos[index[rule.id]] = (r * math.cos(k), r * math.sin(k))
    return pos


def quantise(pos: Sequence[tuple[float, float]]) -> array:
    """Fit into a uint16 square, keeping the aspect ratio."""
    xs = [p[0] for p in pos]
    ys = [p[1] for p in pos]
    lo_x, hi_x, lo_y, hi_y = min(xs), max(xs), min(ys), max(ys)
    span = max(hi_x - lo_x, hi_y - lo_y) or 1.0
    cx, cy = (lo_x + hi_x) / 2, (lo_y + hi_y) / 2
    out = array("H")
    for x, y in pos:
        out.append(min(65535, max(0, round(((x - cx) / span + 0.5) * 65535))))
        out.append(min(65535, max(0, round(((y - cy) / span + 0.5) * 65535))))
    return out


# --- walks -------------------------------------------------------------------


def _numbered(event: Event, index: Mapping[str, int]) -> dict[str, Any]:
    """The event as JSON with node ids replaced by node numbers (key ``nodes`` / ``cited_nodes``)."""
    d = to_dict(event)
    match event:
        case CallEvent() | ResultEvent():
            d["nodes"] = [index[i] for i in d.pop("node_ids")]
        case Answer():
            d["cited_nodes"] = [index[i] for i in d["cited_nodes"]]
        case _:
            pass
    return d


def record_walk(
    graph: Graph,
    index: Mapping[str, int],
    title: str,
    candidates: int,
    explore: bool = False,
    max_iterations: int = DEFAULT_MAX_ITERATIONS,
) -> dict[str, Any]:
    result = Agent(
        graph, RulePolicy(candidates=candidates, explore=explore), max_iterations=max_iterations
    ).run(QUESTION, PROFILE)
    return {
        "title": title,
        "question": QUESTION,
        "iteration_cap": max_iterations,
        "stop_reason": result.stop_reason,
        "tool_calls": sum(1 for e in result.events if isinstance(e, CallEvent)),
        "assessed": len(result.ranked),
        "unassessed": len(result.unassessed),
        "events": [_numbered(e, index) for e in result.events],
    }


# --- export ------------------------------------------------------------------


def export(out_dir: Path, cfg: GeneratorConfig | None = None) -> dict[str, int]:
    """Write every file; returns the byte size of each."""
    cfg = cfg or GeneratorConfig.production()
    graph = generate(cfg)
    order = node_order(graph)
    index = {nid: i for i, nid in enumerate(order)}
    counts = graph.counts()

    types = array("B")
    type_meta: list[dict[str, Any]] = []
    start = 0
    for t, kind in enumerate(KIND_ORDER):
        n = len(graph.nodes_of(kind))
        types.extend([t] * n)
        type_meta.append(
            {
                "key": kind.value,
                "label": LABELS[kind],
                "start": start,
                "count": n,
                "id_prefix": f"{kind.value}:",
                "id_width": ID_WIDTH[kind],
            }
        )
        start += n

    relations = [str(r) for r in Rel]
    edges = array("I")
    edge_rels = array("B")
    for nid in order:
        for rel, dst in graph.edges_of(nid):
            edges.extend((index[nid], index[dst]))
            edge_rels.append(relations.index(str(rel)))

    rule_codes = array("B")
    rule_records = bytearray()
    for node in graph.nodes_of(Kind.RULE):
        c = Constraint(
            node.id,
            "",
            node.attrs["attribute"],
            node.attrs["op"],
            node.attrs["value"],
            node.name,
        )
        f = score(c, PROFILE)
        match (f.verdict, f.missing):
            case (Verdict.PASS, _):
                rule_codes.append(RULE_CODES["pass"])
            case (Verdict.FAIL, _):
                rule_codes.append(RULE_CODES["fail"])
            case (_, True):
                rule_codes.append(RULE_CODES["unknown_missing"])
            case _:
                rule_codes.append(RULE_CODES["unknown_other"])
        rule_records += pack_rule(node.name)

    listing_codes = array("B")
    listing_records = bytearray()
    for number, node in enumerate(graph.nodes_of(Kind.LISTING)):
        listing_codes.append(LISTING_CODES[assess(graph, node.id, PROFILE).verdict])
        listing_records += pack_listing(number, node.name, node.attrs)

    sections = array(
        "B", (HEADINGS.index(n.attrs["heading"]) for n in graph.nodes_of(Kind.SECTION))
    )

    doc_sections = array(
        "H",
        (
            sum(1 for s in graph.ids(did, Rel.IN_DOCUMENT, Direction.IN) if not s.startswith("section:shared:"))
            for lst in graph.nodes_of(Kind.LISTING)
            for did in graph.ids(lst.id, Rel.DOCUMENTED_IN)
        ),
    )
    blobs: dict[str, bytes] = {
        "doc_sections.bin": _le(doc_sections),
        "node_types.bin": types.tobytes(),
        "positions.bin": _le(quantise(seed_layout(graph, order, cfg.seed))),
        "edges.bin": _le(edges),
        "rules.bin": bytes(rule_records),
        "rule_verdicts.bin": rule_codes.tobytes(),
        "listings.bin": bytes(listing_records),
        "listing_verdicts.bin": listing_codes.tobytes(),
        "sections.bin": sections.tobytes(),
        "edge_rels.bin": edge_rels.tobytes(),
    }

    meta: dict[str, Any] = {
        "schema": SCHEMA,
        "synthetic": True,
        "generator": dataclasses.asdict(cfg),
        "counts": {
            "nodes": len(order),
            "edges": len(edges) // 2,
            "nodes_by_type": counts["nodes"],
            "edges_by_relation": counts["edges"],
        },
        "types": type_meta,
        "headings": list(HEADINGS),
        "vocab": {
            "attributes": list(ATTRIBUTES),
            "regions": list(REGIONS),
            "themes": list(THEMES),
            "forms": list(FORMS),
            "relations": relations,
            "quote_template": QUOTE_TEMPLATE,
            "rule_kinds": list(RULE_KINDS),
            "year_base": YEAR_BASE,
        },
        "practices": [n.name for n in graph.nodes_of(Kind.PRACTICE)],
        "funding_programs": [n.name for n in graph.nodes_of(Kind.FUNDING_PROGRAM)],
        "rule_codes": RULE_CODES,
        "listing_codes": {v.value: c for v, c in LISTING_CODES.items()},
        "profile": dict(PROFILE),
        "question": QUESTION,
        "iteration_cap": DEFAULT_MAX_ITERATIONS,
        "walks": [
            record_walk(
                graph, index, "Walk A: two candidates, finishes inside the cap", 2
            ),
            record_walk(
                graph,
                index,
                "Walk B: three candidates, hits the cap and is forced to summarise",
                3,
            ),
            record_walk(
                graph,
                index,
                "Walk C: one candidate, then a tour of the spine (region, document, section, rule)",
                1,
                explore=True,
                max_iterations=EXPLORE_CAP,
            ),
        ],
        "shared_sections": cfg.shared_sections,
    }
    packed = {name: gzip.compress(blob, 9, mtime=0) for name, blob in blobs.items()}
    meta["files"] = {name: {"raw": len(blobs[name]), "gz": len(packed[name])} for name in blobs}
    blobs["meta.json"] = (
        json.dumps(meta, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        + "\n"
    ).encode()

    out_dir.mkdir(parents=True, exist_ok=True)
    for stale in out_dir.glob("*.bin*"):
        stale.unlink()
    sizes: dict[str, int] = {}
    for name, blob in packed.items():
        (out_dir / f"{name}.gz").write_bytes(blob)
        sizes[f"{name}.gz"] = len(blob)
    sizes["meta.json"] = len(blobs["meta.json"])
    (out_dir / "meta.json").write_bytes(blobs["meta.json"])
    return sizes


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Export the synthetic graph for the browser explorer."
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="output directory (default: the site's explorer folder)",
    )
    parser.add_argument(
        "--small",
        action="store_true",
        help="export the small default demo graph (2,000 listings) instead of the production-scale one",
    )
    args = parser.parse_args(argv)
    out = args.out or default_out_dir()
    sizes = export(out, GeneratorConfig() if args.small else GeneratorConfig.production())
    for name, size in sizes.items():
        print(f"{name:<22} {size:>10,} bytes")
    print(f"{'total':<22} {sum(sizes.values()):>10,} bytes -> {out}")


if __name__ == "__main__":
    main()
