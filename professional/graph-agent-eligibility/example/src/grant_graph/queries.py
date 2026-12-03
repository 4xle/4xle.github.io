"""Pure read-only queries over the graph. The tools wrap these with validation.

Every query that can return many rows takes a ``limit`` and reports the true
``total`` so an agent knows when it has seen only a page.
"""

from __future__ import annotations

from collections import Counter, deque
from typing import Any

from grant_graph.graph import Direction, Graph, Kind, Rel

METRICS = (
    "listings_by_region",
    "listings_by_topic",
    "rules_by_attribute",
    "rules_by_op",
    "listings_per_funding_program",
    "listings_per_practice",
)


def search_text(graph: Graph, query: str, limit: int) -> dict[str, Any]:
    """Case-insensitive substring scan over every section body."""
    needle = query.lower()
    hits = [sid for sid, body in graph.text_index if needle in body]
    return {"total": len(hits), "section_ids": hits[:limit]}


def aggregate(graph: Graph, metric: str, limit: int) -> dict[str, Any]:
    match metric:
        case "listings_by_region":
            c = Counter(r for n in graph.nodes_of(Kind.LISTING) for r in n.attrs["regions"])
        case "listings_by_topic":
            c = Counter(t for n in graph.nodes_of(Kind.LISTING) for t in n.attrs["tags"])
        case "rules_by_attribute":
            c = Counter(n.attrs["attribute"] for n in graph.nodes_of(Kind.RULE))
        case "rules_by_op":
            c = Counter(str(n.attrs["op"]) for n in graph.nodes_of(Kind.RULE))
        case "listings_per_funding_program":
            c = Counter({n.id: len(graph.ids(n.id, Rel.FUNDED_BY, Direction.IN)) for n in graph.nodes_of(Kind.FUNDING_PROGRAM)})
        case _:
            c = Counter({n.id: len(graph.ids(n.id, Rel.OFFERS, Direction.IN)) for n in graph.nodes_of(Kind.PRACTICE)})
    rows = sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))
    return {"metric": metric, "groups": len(rows), "top": [{"key": k, "count": v} for k, v in rows[:limit]]}


def filter_rules(graph: Graph, attribute: str | None, op: str | None, limit: int) -> dict[str, Any]:
    hits = [
        n.id
        for n in graph.nodes_of(Kind.RULE)
        if (attribute is None or n.attrs["attribute"] == attribute)
        and (op is None or str(n.attrs["op"]) == op)
    ]
    return {"total": len(hits), "rule_ids": hits[:limit]}


def rule_reach(graph: Graph, rule_id: str, limit: int) -> dict[str, Any]:
    """rule -> holders (listings, practices, funding programmes) -> listings -> funding programmes."""
    holders = graph.ids(rule_id, Rel.REQUIRES, Direction.IN)
    listings: dict[str, None] = {}
    for h in holders:
        match graph.node(h).kind:
            case Kind.LISTING:
                listings[h] = None
            case Kind.PRACTICE:
                listings.update(dict.fromkeys(graph.ids(h, Rel.OFFERS, Direction.IN)))
            case _:
                listings.update(dict.fromkeys(graph.ids(h, Rel.FUNDED_BY, Direction.IN)))
    programs = Counter(f for lid in listings for f in graph.ids(lid, Rel.FUNDED_BY))
    return {
        "holders": len(holders),
        "listings": len(listings),
        "listing_ids": list(listings)[:limit],
        "funding_programs": [{"id": k, "listings": v} for k, v in programs.most_common(limit)],
    }


def practice_programs(graph: Graph, practice_id: str, limit: int) -> dict[str, Any]:
    """practice -> listings that offer it -> funding programmes behind them, with counts."""
    listings = graph.ids(practice_id, Rel.OFFERS, Direction.IN)
    programs = Counter(f for lid in listings for f in graph.ids(lid, Rel.FUNDED_BY))
    return {
        "listings": len(listings),
        "funding_programs": [{"id": k, "listings": v} for k, v in programs.most_common(limit)],
    }


def listings_for(graph: Graph, node_id: str, rel: Rel, limit: int) -> dict[str, Any]:
    ids = graph.ids(node_id, rel, Direction.IN)
    return {"total": len(ids), "listing_ids": ids[:limit]}


def shared_rules(graph: Graph, a: str, b: str, limit: int) -> dict[str, Any]:
    """Rules required by both nodes, resolving a listing to itself plus its holders."""

    def holders(node_id: str) -> list[str]:
        match graph.node(node_id).kind:
            case Kind.LISTING:
                return [h.id for h in graph.rule_holders(node_id)]
            case _:
                return [node_id]

    ra = {r for h in holders(a) for r in graph.ids(h, Rel.REQUIRES)}
    rb = {r for h in holders(b) for r in graph.ids(h, Rel.REQUIRES)}
    both = sorted(ra & rb)
    return {"total": len(both), "rule_ids": both[:limit]}


def shortest_path(graph: Graph, src: str, dst: str, max_depth: int) -> dict[str, Any]:
    """Breadth-first search over edges in both directions, capped at ``max_depth`` hops."""
    prev: dict[str, tuple[str, str] | None] = {src: None}
    frontier = deque([(src, 0)])
    while frontier:
        cur, depth = frontier.popleft()
        if cur == dst:
            break
        if depth == max_depth:
            continue
        for direction in (Direction.OUT, Direction.IN):
            for rel in Rel:
                for nxt in graph.ids(cur, rel, direction):
                    if nxt not in prev:
                        prev[nxt] = (cur, f"{rel}{'' if direction is Direction.OUT else ' (reverse)'}")
                        frontier.append((nxt, depth + 1))
    if dst not in prev:
        return {"found": False, "max_depth": max_depth, "path": []}
    path: list[dict[str, str]] = []
    node: str | None = dst
    while node is not None:
        step = prev[node]
        path.append({"node": node, "via": step[1] if step else ""})
        node = step[0] if step else None
    path.reverse()
    return {"found": True, "hops": len(path) - 1, "path": path}


def stackable_with(graph: Graph, listing_id: str, limit: int) -> dict[str, Any]:
    """Listings offering one of the same practices but funded by none of the same programmes."""
    mine = frozenset(graph.ids(listing_id, Rel.FUNDED_BY))
    options: dict[str, list[str]] = {}
    for practice in graph.ids(listing_id, Rel.OFFERS):
        for other in graph.ids(practice, Rel.OFFERS, Direction.IN):
            funders = graph.ids(other, Rel.FUNDED_BY)
            if other != listing_id and not mine & frozenset(funders):
                options.setdefault(other, funders)
    return {
        "total": len(options),
        "options": [
            {"listing_id": k, "funding_programs": v}
            for k, v in list(options.items())[:limit]
        ],
    }
