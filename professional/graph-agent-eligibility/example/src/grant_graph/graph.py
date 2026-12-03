"""A typed knowledge graph of grant listings.

    region <--available_in-- listing --documented_in--> document <--in_document-- section
    region <--issued_in----- funding_program                                         ^
    practice --appears_in--> document                           rule --grounded_in---+
    listing --requires-----> rule
    listing --offers-------> practice --requires--> rule
    listing --funded_by----> funding_program --requires--> rule

The first three lines are the connectivity spine: region -> listing -> document
-> section -> rule, the route an agent follows to find the sentence a rule came
from. Edges are stored in both directions so a walk can go from a rule back to the
practices that require it, the listings that offer those practices, and the
funding programmes behind those listings (rule -> practice -> listing ->
funding_program).
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from functools import cached_property
from importlib.resources import files
from pathlib import Path
from typing import Any


class Kind(StrEnum):
    LISTING = "listing"
    SECTION = "section"
    RULE = "rule"
    PRACTICE = "practice"
    FUNDING_PROGRAM = "funding_program"
    REGION = "region"
    DOCUMENT = "document"


class Rel(StrEnum):
    REQUIRES = "requires"
    OFFERS = "offers"
    FUNDED_BY = "funded_by"
    AVAILABLE_IN = "available_in"  # listing -> region
    ISSUED_IN = "issued_in"  # funding_program -> region
    DOCUMENTED_IN = "documented_in"  # listing -> document
    IN_DOCUMENT = "in_document"  # section -> document
    APPEARS_IN = "appears_in"  # practice -> document
    GROUNDED_IN = "grounded_in"  # rule -> section (the passage it was read from)


class Direction(StrEnum):
    OUT = "out"
    IN = "in"


@dataclass(frozen=True, slots=True)
class Node:
    id: str
    kind: Kind
    name: str
    attrs: Mapping[str, Any] = field(default_factory=dict)


class Graph:
    """Adjacency-list graph with typed edges. Insertion order is preserved so walks are deterministic."""

    def __init__(self) -> None:
        self._nodes: dict[str, Node] = {}
        self._out: dict[str, list[tuple[Rel, str]]] = {}
        self._in: dict[str, list[tuple[Rel, str]]] = {}
        self._by_kind: dict[Kind, list[str]] = {k: [] for k in Kind}
        self._edge_counts: Counter[Rel] = Counter()

    def add_node(self, node: Node) -> None:
        if node.id in self._nodes:
            raise ValueError(f"duplicate node id: {node.id}")
        self._nodes[node.id] = node
        self._by_kind[node.kind].append(node.id)

    def add_edge(self, src: str, rel: Rel, dst: str) -> None:
        for node_id in (src, dst):
            if node_id not in self._nodes:
                raise ValueError(f"edge references unknown node: {node_id}")
        self._out.setdefault(src, []).append((rel, dst))
        self._in.setdefault(dst, []).append((rel, src))
        self._edge_counts[rel] += 1

    def has(self, node_id: str) -> bool:
        return node_id in self._nodes

    def find(self, node_id: str) -> Node | None:
        return self._nodes.get(node_id)

    def node(self, node_id: str) -> Node:
        return self._nodes[node_id]

    def ids(
        self, node_id: str, rel: Rel, direction: Direction = Direction.OUT
    ) -> list[str]:
        """Neighbour ids along one relation, in insertion order."""
        match direction:
            case Direction.OUT:
                edges = self._out.get(node_id, ())
            case Direction.IN:
                edges = self._in.get(node_id, ())
        return [other for r, other in edges if r is rel]

    def neighbours(
        self, node_id: str, rel: Rel, direction: Direction = Direction.OUT
    ) -> list[Node]:
        return [self._nodes[i] for i in self.ids(node_id, rel, direction)]

    def degree(self, node_id: str) -> dict[str, dict[str, int]]:
        """Edge counts at a node, split by direction and relation."""
        return {
            "out": dict(Counter(str(r) for r, _ in self._out.get(node_id, ()))),
            "in": dict(Counter(str(r) for r, _ in self._in.get(node_id, ()))),
        }

    def edges_of(self, node_id: str) -> list[tuple[Rel, str]]:
        return list(self._out.get(node_id, ()))

    def nodes_of(self, kind: Kind) -> list[Node]:
        return [self._nodes[i] for i in self._by_kind[kind]]

    def count(self, kind: Kind) -> int:
        return len(self._by_kind[kind])

    def rule_holders(self, listing_id: str) -> list[Node]:
        """The listing, its practices and its funding programmes: every node whose rules decide it."""
        return [
            self._nodes[listing_id],
            *self.neighbours(listing_id, Rel.OFFERS),
            *self.neighbours(listing_id, Rel.FUNDED_BY),
        ]

    def counts(self) -> dict[str, dict[str, int]]:
        return {
            "nodes": {str(k): len(v) for k, v in self._by_kind.items()},
            "edges": {str(r): self._edge_counts[r] for r in Rel},
        }

    @cached_property
    def topics(self) -> tuple[str, ...]:
        """Every topic tag used by any listing (built once; the corpus is read-only)."""
        return tuple(
            sorted({t for n in self.nodes_of(Kind.LISTING) for t in n.attrs["tags"]})
        )

    @cached_property
    def text_index(self) -> tuple[tuple[str, str], ...]:
        """(section id, lower-cased body) for every section, built once for ``search_text``."""
        return tuple(
            (n.id, str(n.attrs["body"]).lower()) for n in self.nodes_of(Kind.SECTION)
        )


def load_graph(path: Path | None) -> Graph:
    """Load a graph from JSON; ``None`` loads the small bundled hand-written sample."""
    match path:
        case None:
            text = (
                files("grant_graph")
                .joinpath("data/sample_graph.json")
                .read_text(encoding="utf-8")
            )
        case _:
            text = path.read_text(encoding="utf-8")
    raw = json.loads(text)
    graph = Graph()
    for item in raw["nodes"]:
        graph.add_node(
            Node(item["id"], Kind(item["kind"]), item["name"], item.get("attrs", {}))
        )
    for src, rel, dst in raw["edges"]:
        graph.add_edge(src, Rel(rel), dst)
    return graph
