"""The agent's trace as a typed event stream.

A debugging view of an agent needs more than a list of tool names. It needs the
plan, the reasoning that led to each call, the nodes each call touched, what came
back, how many candidates were still alive and, at the end, which nodes the answer
leans on. ``Agent.run`` emits these events as it goes and the explorer replays
them: an avatar walks the graph along the edges between the nodes each step touched.

Seven event types, each serialised with a ``type`` tag:

    decompose    the sub-questions the policy split the question into
    phase        the agent moved to a new stage (locate, read, assess, answer)
    thought      one line of reasoning offered before a call
    tool_call    the call: tool name, arguments, the node ids named in the arguments
    tool_result  a one-line summary of the result and the node ids it mentions
    context      candidates still alive and how many distinct nodes the run has touched
    answer       the final markdown and the node ids it cites
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Any, ClassVar

from grant_graph.constraints import Verdict
from grant_graph.graph import Graph

MAX_NODE_IDS = 60  # a result can mention hundreds of ids; a step shows at most this many


@dataclass(frozen=True)
class Decompose:
    type: ClassVar[str] = "decompose"
    sub_questions: tuple[str, ...]


@dataclass(frozen=True)
class Phase:
    type: ClassVar[str] = "phase"
    name: str


@dataclass(frozen=True)
class Thought:
    type: ClassVar[str] = "thought"
    text: str


@dataclass(frozen=True)
class CallEvent:
    type: ClassVar[str] = "tool_call"
    tool: str
    args: Mapping[str, Any]
    node_ids: tuple[str, ...]


@dataclass(frozen=True)
class ResultEvent:
    type: ClassVar[str] = "tool_result"
    tool: str
    ok: bool
    summary: str
    node_ids: tuple[str, ...]
    node_total: int
    verdict: str = ""  # set for evaluate results: pass, fail or unknown


@dataclass(frozen=True)
class Context:
    type: ClassVar[str] = "context"
    survivors: int
    touched_count: int


@dataclass(frozen=True)
class Answer:
    type: ClassVar[str] = "answer"
    markdown: str
    cited_nodes: tuple[str, ...]


Event = Decompose | Phase | Thought | CallEvent | ResultEvent | Context | Answer


def phase_of(tool: str) -> str:
    """Which stage of the run a tool belongs to."""
    match tool:
        case "stats" | "aggregate" | "find_listings" | "search_text" | "filter_rules":
            return "locate"
        case "evaluate":
            return "assess"
        case "get_node" | "neighbours" | "shortest_path" | "rule_reach" | "shared_rules":
            return "navigate"
        case _:
            return "read"


def to_dict(event: Event) -> dict[str, Any]:
    """JSON-safe form with the ``type`` tag first."""
    return {"type": event.type, **_plain(dataclasses.asdict(event))}


def _plain(value: Any) -> Any:
    match value:
        case Mapping():
            return {str(k): _plain(v) for k, v in value.items()}
        case list() | tuple():
            return [_plain(v) for v in value]
        case str() | int() | float() | bool() | None:
            return value
        case _:
            return str(value)


def node_ids_in(value: Any, graph: Graph) -> Iterator[str]:
    """Every graph node id mentioned anywhere in a tool argument or result, in order."""
    match value:
        case str() if graph.has(value):
            yield value
        case Enum():
            return
        case Mapping():
            for v in value.values():
                yield from node_ids_in(v, graph)
        case list() | tuple():
            for v in value:
                yield from node_ids_in(v, graph)
        case _ if dataclasses.is_dataclass(value) and not isinstance(value, type):
            for f in dataclasses.fields(value):
                yield from node_ids_in(getattr(value, f.name), graph)
        case _:
            return


def summarise_result(tool: str, ok: bool, data: Mapping[str, Any], error: str = "") -> str:
    """One line describing a tool result, as the debugging page shows it."""
    if not ok:
        return f"error returned to the model: {error}"
    match tool:
        case "find_listings":
            return f"{data['total']:,} listings match; the first {len(data['listings'])} were returned"
        case "get_listing":
            return (
                f"{len(data['regions'])} region(s), {len(data['practices'])} practice(s), "
                f"{len(data['funding_programs'])} funding programme(s), "
                f"{data['sections']} section(s); rule holders: {len(data['rule_holders'])}"
            )
        case "get_listing_documents":
            return f"{len(data['documents'])} document(s)"
        case "get_sections":
            return f"{len(data['sections'])} section(s) in {data['document_id']}"
        case "get_document_graph":
            return (
                f"{len(data['sections'])} section(s), {len(data['claims'])} grounded rule(s), "
                f"{len(data['practices'])} practice(s) appear in {data['document_id']}"
            )
        case "get_listing_claims":
            return f"{len(data['claims'])} rule(s) on {data['listing_id']}, each with its source passage"
        case "get_practice_canonical":
            return (
                f"{data['name']}: {len(data['rules'])} rule(s), offered by "
                f"{data['listing_count']:,} listing(s), in {data['document_count']:,} document(s)"
            )
        case "find_stackability":
            return f"{data['total']:,} listing(s) offer the same practice under a different funder"
        case "read_rules":
            return f"{len(data['rules'])} rule(s) read on {data['node_id']}"
        case "evaluate":
            a = data["assessment"]
            counts = {v: len(a.with_verdict(v)) for v in Verdict}
            return (
                f"{a.listing_id}: {a.verdict.value.upper()} "
                f"({counts[Verdict.PASS]} pass, {counts[Verdict.FAIL]} fail, "
                f"{counts[Verdict.UNKNOWN]} unknown)"
            )
        case _:
            return "ok"
