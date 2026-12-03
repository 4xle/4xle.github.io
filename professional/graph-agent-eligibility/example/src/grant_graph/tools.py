"""The 23 read-only graph tools an agent can call, with argument hardening and a grounding guard.

Tools never raise for bad input from the model: an invalid call returns a failed
``ToolResult`` whose error text is fed back to the policy as an observation, the
same way a tool-use API returns an error block to the model.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from grant_graph import queries
from grant_graph.eligibility import assess, constraints_of
from grant_graph.graph import Direction, Graph, Kind, Node, Rel

LIMIT_MAX = 50


@dataclass(frozen=True)
class Param:
    name: str
    type: type
    required: bool
    description: str
    choices: tuple[str, ...] = ()
    minimum: int | None = None
    maximum: int | None = None
    max_length: int | None = None
    max_items: int | None = None


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    params: tuple[Param, ...]


@dataclass(frozen=True)
class ToolResult:
    ok: bool
    data: Mapping[str, Any] = field(default_factory=dict)
    error: str = ""


def _fail(message: str) -> ToolResult:
    return ToolResult(ok=False, error=message)


def _ok(**data: Any) -> ToolResult:
    return ToolResult(ok=True, data=data)


def _id(name: str, description: str) -> Param:
    return Param(name, str, True, description, max_length=64)


_LIMIT = Param(
    "limit", int, False, "Rows to return (default 10)", minimum=1, maximum=LIMIT_MAX
)


class GraphTools:
    """One tool session per agent run: it remembers which nodes' rules have been read."""

    def __init__(self, graph: Graph, profile: Mapping[str, Any]) -> None:
        self._graph = graph
        self._profile = profile
        self._rules_read: dict[str, None] = {}
        regions = tuple(
            sorted(
                {r for n in graph.nodes_of(Kind.LISTING) for r in n.attrs["regions"]}
            )
        )
        self._specs = {s.name: s for s in _specs(graph.topics, regions)}

    def specs(self) -> tuple[ToolSpec, ...]:
        return tuple(self._specs.values())

    def call(self, name: str, args: Mapping[str, Any]) -> ToolResult:
        match (name, args):
            case (str(), Mapping()):
                pass
            case (str(), _):
                return _fail(
                    f"{name}: arguments must be an object, got {type(args).__name__}"
                )
            case _:
                return _fail(f"tool name must be str, got {type(name).__name__}")
        match self._specs.get(name):
            case None:
                return _fail(
                    f"unknown tool {name!r}; available: {', '.join(self._specs)}"
                )
            case ToolSpec() as spec:
                if problem := _validate(spec, args):
                    return _fail(problem)
                return getattr(self, f"_{name}")(**args)

    # --- helpers ----------------------------------------------------------- #

    def _expect(self, node_id: str, *kinds: Kind) -> Node | ToolResult:
        match self._graph.find(node_id):
            case None:
                return _fail(f"unknown node id {node_id!r}")
            case Node(kind=k) as node if k in kinds:
                return node
            case Node(kind=k):
                wanted = " or ".join(str(x) for x in kinds)
                return _fail(f"{node_id!r} is a {k}, expected {wanted}")

    # --- tool bodies ------------------------------------------------------- #

    def _stats(self) -> ToolResult:
        return _ok(**self._graph.counts())

    def _get_node(self, node_id: str) -> ToolResult:
        match self._expect(node_id, *Kind):
            case ToolResult() as err:
                return err
            case Node() as n:
                attrs = {k: v for k, v in n.attrs.items() if k != "body"}
                return _ok(
                    id=n.id,
                    kind=str(n.kind),
                    name=n.name,
                    attrs=attrs,
                    degree=self._graph.degree(n.id),
                )

    def _neighbours(
        self, node_id: str, rel: str, direction: str = "out", limit: int = 10
    ) -> ToolResult:
        match self._expect(node_id, *Kind):
            case ToolResult() as err:
                return err
            case Node():
                ids = self._graph.ids(node_id, Rel(rel), Direction(direction))
                return _ok(total=len(ids), ids=ids[:limit])

    def _find_listings(
        self,
        region: str | None = None,
        topics: list[str] | None = None,
        limit: int = 10,
    ) -> ToolResult:
        wanted = frozenset(topics or [])
        hits = [
            n
            for n in self._graph.nodes_of(Kind.LISTING)
            if (region is None or region in n.attrs["regions"])
            and (not wanted or wanted & frozenset(n.attrs["tags"]))
        ]
        return _ok(
            total=len(hits),
            listings=[
                {"id": n.id, "name": n.name, "tags": list(n.attrs["tags"])}
                for n in hits[:limit]
            ],
        )

    def _get_listing(self, listing_id: str) -> ToolResult:
        match self._expect(listing_id, Kind.LISTING):
            case ToolResult() as err:
                return err
            case Node() as n:
                g = self._graph
                return _ok(
                    id=n.id,
                    name=n.name,
                    regions=g.ids(n.id, Rel.AVAILABLE_IN),
                    documents=g.ids(n.id, Rel.DOCUMENTED_IN),
                    practices=g.ids(n.id, Rel.OFFERS),
                    funding_programs=g.ids(n.id, Rel.FUNDED_BY),
                    sections=sum(
                        len(g.ids(d, Rel.IN_DOCUMENT, Direction.IN))
                        for d in g.ids(n.id, Rel.DOCUMENTED_IN)
                    ),
                    rule_holders=[h.id for h in g.rule_holders(n.id)],
                )

    def _get_listing_documents(self, listing_id: str) -> ToolResult:
        match self._expect(listing_id, Kind.LISTING):
            case ToolResult() as err:
                return err
            case Node() as n:
                g = self._graph
                return _ok(
                    listing_id=n.id,
                    documents=[
                        {
                            "id": d.id,
                            "name": d.name,
                            "sections": len(g.ids(d.id, Rel.IN_DOCUMENT, Direction.IN)),
                        }
                        for d in g.neighbours(n.id, Rel.DOCUMENTED_IN)
                    ],
                )

    def _get_sections(self, document_id: str) -> ToolResult:
        match self._expect(document_id, Kind.DOCUMENT):
            case ToolResult() as err:
                return err
            case Node() as n:
                secs = self._graph.neighbours(n.id, Rel.IN_DOCUMENT, Direction.IN)
                return _ok(
                    document_id=n.id,
                    sections=[{"id": s.id, "heading": s.attrs["heading"]} for s in secs],
                )

    def _claims(self, holder_id: str) -> list[dict[str, Any]]:
        """Rules a node requires, each with the passage it was read from when it has one."""
        g = self._graph
        claims = []
        for rule in g.neighbours(holder_id, Rel.REQUIRES):
            section = next(iter(g.ids(rule.id, Rel.GROUNDED_IN)), None)
            document = (
                next(iter(g.ids(section, Rel.IN_DOCUMENT)), None) if section else None
            )
            claims.append(
                {
                    "rule_id": rule.id,
                    "text": rule.name,
                    "quote": rule.attrs.get("quote"),
                    "section_id": section,
                    "document_id": document,
                }
            )
        return claims

    def _get_listing_claims(self, listing_id: str) -> ToolResult:
        match self._expect(listing_id, Kind.LISTING):
            case ToolResult() as err:
                return err
            case Node() as n:
                return _ok(listing_id=n.id, claims=self._claims(n.id))

    def _get_document_graph(self, document_id: str) -> ToolResult:
        match self._expect(document_id, Kind.DOCUMENT):
            case ToolResult() as err:
                return err
            case Node() as n:
                g = self._graph
                sections = g.ids(n.id, Rel.IN_DOCUMENT, Direction.IN)
                return _ok(
                    document_id=n.id,
                    listing_id=next(
                        iter(g.ids(n.id, Rel.DOCUMENTED_IN, Direction.IN)), None
                    ),
                    sections=sections,
                    claims=[
                        {"rule_id": r, "section_id": s}
                        for s in sections
                        for r in g.ids(s, Rel.GROUNDED_IN, Direction.IN)
                    ],
                    practices=g.ids(n.id, Rel.APPEARS_IN, Direction.IN),
                )

    def _get_practice_canonical(self, practice_id: str) -> ToolResult:
        match self._expect(practice_id, Kind.PRACTICE):
            case ToolResult() as err:
                return err
            case Node() as n:
                g = self._graph
                return _ok(
                    id=n.id,
                    name=n.name,
                    theme=n.attrs.get("theme"),
                    rules=[
                        {"rule_id": r.id, "text": r.name}
                        for r in g.neighbours(n.id, Rel.REQUIRES)
                    ],
                    listing_count=len(g.ids(n.id, Rel.OFFERS, Direction.IN)),
                    document_count=len(g.ids(n.id, Rel.APPEARS_IN)),
                )

    def _find_stackability(self, listing_id: str, limit: int = 10) -> ToolResult:
        match self._expect(listing_id, Kind.LISTING):
            case ToolResult() as err:
                return err
            case Node() as n:
                return _ok(**queries.stackable_with(self._graph, n.id, limit))

    def _read_section(self, section_id: str) -> ToolResult:
        match self._expect(section_id, Kind.SECTION):
            case ToolResult() as err:
                return err
            case Node() as n:
                return _ok(id=n.id, heading=n.attrs["heading"], body=n.attrs["body"])

    def _search_text(self, query: str, limit: int = 10) -> ToolResult:
        return _ok(**queries.search_text(self._graph, query, limit))

    def _read_rules(self, node_id: str) -> ToolResult:
        match self._expect(node_id, Kind.LISTING, Kind.PRACTICE, Kind.FUNDING_PROGRAM):
            case ToolResult() as err:
                return err
            case Node() as n:
                self._rules_read[n.id] = None
                rules = [
                    {
                        "rule_id": c.rule_id,
                        "attribute": c.attribute,
                        "op": c.op,
                        "value": c.value,
                        "text": c.text,
                    }
                    for c in constraints_of(self._graph, n)
                ]
                return _ok(node_id=n.id, rules=rules)

    def _filter_rules(
        self, attribute: str | None = None, op: str | None = None, limit: int = 10
    ) -> ToolResult:
        return _ok(**queries.filter_rules(self._graph, attribute, op, limit))

    def _aggregate(self, metric: str, limit: int = 10) -> ToolResult:
        return _ok(**queries.aggregate(self._graph, metric, limit))

    def _listings_for_practice(self, practice_id: str, limit: int = 10) -> ToolResult:
        match self._expect(practice_id, Kind.PRACTICE):
            case ToolResult() as err:
                return err
            case Node() as n:
                return _ok(**queries.listings_for(self._graph, n.id, Rel.OFFERS, limit))

    def _listings_for_program(self, program_id: str, limit: int = 10) -> ToolResult:
        match self._expect(program_id, Kind.FUNDING_PROGRAM):
            case ToolResult() as err:
                return err
            case Node() as n:
                return _ok(
                    **queries.listings_for(self._graph, n.id, Rel.FUNDED_BY, limit)
                )

    def _practice_programs(self, practice_id: str, limit: int = 10) -> ToolResult:
        match self._expect(practice_id, Kind.PRACTICE):
            case ToolResult() as err:
                return err
            case Node() as n:
                return _ok(**queries.practice_programs(self._graph, n.id, limit))

    def _rule_reach(self, rule_id: str, limit: int = 10) -> ToolResult:
        match self._expect(rule_id, Kind.RULE):
            case ToolResult() as err:
                return err
            case Node() as n:
                return _ok(**queries.rule_reach(self._graph, n.id, limit))

    def _shortest_path(
        self, source: str, target: str, max_depth: int = 6
    ) -> ToolResult:
        for node_id in (source, target):
            match self._expect(node_id, *Kind):
                case ToolResult() as err:
                    return err
        return _ok(**queries.shortest_path(self._graph, source, target, max_depth))

    def _shared_rules(self, a: str, b: str, limit: int = 10) -> ToolResult:
        for node_id in (a, b):
            match self._expect(
                node_id, Kind.LISTING, Kind.PRACTICE, Kind.FUNDING_PROGRAM
            ):
                case ToolResult() as err:
                    return err
        return _ok(**queries.shared_rules(self._graph, a, b, limit))

    def _evaluate(self, listing_id: str) -> ToolResult:
        match self._expect(listing_id, Kind.LISTING):
            case ToolResult() as err:
                return err
            case Node():
                # Grounding guard: the agent may only score rules it has actually looked at.
                unread = [
                    h.id
                    for h in self._graph.rule_holders(listing_id)
                    if h.id not in self._rules_read
                ]
                if unread:
                    return _fail(
                        f"read_rules has not been called for: {', '.join(unread)}"
                    )
                return _ok(assessment=assess(self._graph, listing_id, self._profile))


def _specs(topics: tuple[str, ...], regions: tuple[str, ...]) -> tuple[ToolSpec, ...]:
    holder = "A listing, practice or funding programme id"
    return (
        ToolSpec("stats", "Node and edge counts by kind and relation.", ()),
        ToolSpec(
            "get_node",
            "Read one node's kind, name, attributes and degree.",
            (_id("node_id", "Any node id"),),
        ),
        ToolSpec(
            "neighbours",
            "Ids adjacent to a node along one relation and direction.",
            (
                _id("node_id", "Any node id"),
                Param("rel", str, True, "Relation", choices=tuple(str(r) for r in Rel)),
                Param(
                    "direction",
                    str,
                    False,
                    "out (default) or in",
                    choices=tuple(str(d) for d in Direction),
                ),
                _LIMIT,
            ),
        ),
        ToolSpec(
            "find_listings",
            "Find listings by region and/or topics; returns the total match count and a page.",
            (
                Param("region", str, False, "Applicant region", choices=regions),
                Param(
                    "topics",
                    list,
                    False,
                    "Topic tags to match",
                    choices=topics,
                    max_items=8,
                ),
                _LIMIT,
            ),
        ),
        ToolSpec(
            "get_listing",
            "Read a listing: its regions, documents, practices, funding programmes and rule holders.",
            (_id("listing_id", "A listing id"),),
        ),
        ToolSpec(
            "get_listing_documents",
            "List the documents that describe a listing.",
            (_id("listing_id", "A listing id"),),
        ),
        ToolSpec(
            "get_sections",
            "List a document's sections.",
            (_id("document_id", "A document id"),),
        ),
        ToolSpec(
            "read_section",
            "Read one section's text.",
            (_id("section_id", "A section id"),),
        ),
        ToolSpec(
            "search_text",
            "Substring search over every section body.",
            (Param("query", str, True, "Text to find", max_length=80), _LIMIT),
        ),
        ToolSpec(
            "read_rules",
            "Read the rules attached to a listing, practice or funding programme.",
            (_id("node_id", holder),),
        ),
        ToolSpec(
            "get_listing_claims",
            "A listing's own rules, each with the source passage it was read from. Does not count as reading its rules.",
            (_id("listing_id", "A listing id"),),
        ),
        ToolSpec(
            "filter_rules",
            "Find rules by attribute and/or operator.",
            (
                Param("attribute", str, False, "Rule attribute", max_length=40),
                Param("op", str, False, "Rule operator", max_length=16),
                _LIMIT,
            ),
        ),
        ToolSpec(
            "aggregate",
            "Grouped counts across the whole graph.",
            (Param("metric", str, True, "Metric", choices=queries.METRICS), _LIMIT),
        ),
        ToolSpec(
            "listings_for_practice",
            "Listings that offer a practice.",
            (_id("practice_id", "A practice id"), _LIMIT),
        ),
        ToolSpec(
            "listings_for_program",
            "Listings funded by a funding programme.",
            (_id("program_id", "A funding programme id"), _LIMIT),
        ),
        ToolSpec(
            "practice_programs",
            "Funding programmes behind the listings that offer a practice.",
            (_id("practice_id", "A practice id"), _LIMIT),
        ),
        ToolSpec(
            "get_practice_canonical",
            "One practice with its rules and how widely it is offered and documented.",
            (_id("practice_id", "A practice id"),),
        ),
        ToolSpec(
            "get_document_graph",
            "A document's local graph: its sections, the rules grounded in them and the practices that appear in it.",
            (_id("document_id", "A document id"),),
        ),
        ToolSpec(
            "rule_reach",
            "Follow a rule to its holders, listings and funding programmes.",
            (_id("rule_id", "A rule id"), _LIMIT),
        ),
        ToolSpec(
            "shortest_path",
            "Shortest path between two nodes, ignoring edge direction.",
            (
                _id("source", "Start node id"),
                _id("target", "End node id"),
                Param(
                    "max_depth", int, False, "Hop cap (default 6)", minimum=1, maximum=8
                ),
            ),
        ),
        ToolSpec(
            "shared_rules",
            "Rules two nodes both require.",
            (_id("a", "First node id"), _id("b", "Second node id"), _LIMIT),
        ),
        ToolSpec(
            "find_stackability",
            "Other listings that offer the same practice under a different funding programme.",
            (_id("listing_id", "A listing id"), _LIMIT),
        ),
        ToolSpec(
            "evaluate",
            "Score a listing's rules against the applicant. Refused until its rules have been read.",
            (_id("listing_id", "A listing id"),),
        ),
    )


def _check(spec: ToolSpec, p: Param, value: Any) -> str:
    """Problem with one argument value, or an empty string."""
    where = f"{spec.name}: {p.name!r}"
    match value:
        case bool() if p.type is not bool:
            return f"{where} must be {p.type.__name__}, got bool"
        case _ if not isinstance(value, p.type):
            return f"{where} must be {p.type.__name__}, got {type(value).__name__}"
        case int() if (p.minimum is not None and value < p.minimum) or (
            p.maximum is not None and value > p.maximum
        ):
            return f"{where} must be between {p.minimum} and {p.maximum}, got {value}"
        case str() if p.max_length is not None and len(value) > p.max_length:
            return f"{where} is longer than {p.max_length} characters"
        case str() if p.choices and value not in p.choices:
            return f"{where}: unknown value {value!r}; choose from {list(p.choices)}"
        case list() if not all(isinstance(i, str) for i in value):
            return f"{where} must contain only str items"
        case list() if p.max_items is not None and len(value) > p.max_items:
            return f"{where} has more than {p.max_items} items"
        case list() if p.choices and (
            bad := sorted(frozenset(value) - frozenset(p.choices))
        ):
            return f"{where}: unknown {p.name} {bad}; choose from {list(p.choices)}"
        case _:
            return ""


def _validate(spec: ToolSpec, args: Mapping[str, Any]) -> str:
    """Return a human-readable problem, or an empty string when the arguments are valid."""
    known = {p.name: p for p in spec.params}
    if extra := sorted(str(k) for k in args if k not in known):
        return f"{spec.name}: unexpected argument(s) {', '.join(extra)}"
    for p in spec.params:
        if p.name not in args:
            if p.required:
                return f"{spec.name}: missing required argument {p.name!r}"
            continue
        if problem := _check(spec, p, args[p.name]):
            return problem
    return ""
