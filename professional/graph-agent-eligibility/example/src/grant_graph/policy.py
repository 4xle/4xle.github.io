"""Policies decide the next tool call. In production this is an LLM in a tool-use loop;
here ``RulePolicy`` is a deterministic scripted stand-in so the whole agent runs and
tests offline, with no network.

The policy sees exactly what a model would: the question, the applicant profile,
the tool specs and every observation so far. It returns either a ``ToolCall`` or
``Finish``. When the iteration cap is hit the loop calls ``summarise`` once with
no tools, the way a real loop asks a model for a final answer from what it has.
"""

from __future__ import annotations

import re
from collections.abc import Generator, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from grant_graph.tools import ToolResult, ToolSpec


@dataclass(frozen=True)
class ToolCall:
    tool: str
    args: Mapping[str, Any] = field(default_factory=dict)
    thought: str = ""  # one line of reasoning offered before the call; shown in the trace, never executed


@dataclass(frozen=True)
class Finish:
    rationale: str


Decision = ToolCall | Finish


@dataclass(frozen=True)
class Observation:
    call: ToolCall
    result: ToolResult


@dataclass(frozen=True)
class AgentView:
    question: str
    profile: Mapping[str, Any]
    tools: tuple[ToolSpec, ...]
    observations: tuple[Observation, ...]


class Policy(Protocol):
    def decompose(self, view: AgentView) -> tuple[str, ...]: ...

    def decide(self, view: AgentView) -> Decision: ...

    def summarise(self, view: AgentView) -> str: ...


def _singular(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") else word


def match_topics(question: str, vocabulary: Iterable[str]) -> list[str]:
    """Map question words onto the topic tags the find_listings tool accepts."""
    words = {_singular(w) for w in re.findall(r"[a-z]+", question.lower())}
    return sorted(t for t in vocabulary if _singular(t) in words)


def _key(call: ToolCall) -> tuple[str, str]:
    return call.tool, repr(sorted(call.args.items()))


def _done(view: AgentView) -> dict[tuple[str, str], ToolResult]:
    """Successful results so far, keyed by the exact call that produced them."""
    return {_key(o.call): o.result for o in view.observations if o.result.ok}


Plan = Generator[ToolCall, ToolResult, str]


class RulePolicy:
    """A plan: find -> open each candidate -> read every rule holder -> (explore) -> evaluate.

    ``_plan`` is a generator that yields the call it wants next and receives the
    result. ``decide`` replays it against the observations so far and returns the
    first call that has no successful result yet, so the policy is stateless and
    a repeated or failed call is simply asked for again.
    """

    def __init__(self, candidates: int = 3, explore: bool = False) -> None:
        self._candidates = candidates
        self._explore = explore

    def decide(self, view: AgentView) -> Decision:
        done = _done(view)
        plan = self._plan(view)
        try:
            call = next(plan)
            while True:
                match done.get(_key(call)):
                    case None:
                        return call
                    case result:
                        call = plan.send(result)
        except StopIteration as stop:
            return Finish(stop.value)

    def decompose(self, view: AgentView) -> tuple[str, ...]:
        return (
            "Which listings are open in the applicant's region and on these topics?",
            "What rules do each candidate, its practices and its funders impose, and where is each stated?",
            "Does the applicant meet every rule, fail one, or leave it unknown?",
        )

    def summarise(self, view: AgentView) -> str:
        calls = len(view.observations)
        evaluated = sum(
            1 for o in view.observations if o.call.tool == "evaluate" and o.result.ok
        )
        return (
            f"Iteration cap reached after {calls} tool call(s); "
            f"{evaluated} listing(s) evaluated. Remaining candidates were not assessed."
        )

    # --- the plan ---------------------------------------------------------- #

    def _plan(self, view: AgentView) -> Plan:
        args = {**self._search_args(view), "limit": self._candidates}
        found = yield ToolCall(
            "find_listings",
            args,
            "Start from the question: narrow the corpus by the applicant's region and the topics it names.",
        )
        listing_ids = [item["id"] for item in found.data["listings"]]

        holders: dict[str, list[str]] = {}
        for lid in listing_ids:
            opened = yield ToolCall(
                "get_listing",
                {"listing_id": lid},
                f"Open {lid} to see which practices and funders hold rules for it.",
            )
            holders[lid] = opened.data["rule_holders"]

        rule_ids: list[str] = []
        for lid in listing_ids:
            for node_id in holders[lid]:
                read = yield ToolCall(
                    "read_rules",
                    {"node_id": node_id},
                    f"Read the rules on {node_id} before scoring anything that depends on it.",
                )
                rule_ids += [r["rule_id"] for r in read.data["rules"]]

        if self._explore and listing_ids:
            yield from self._tour(listing_ids, holders, rule_ids)

        for lid in listing_ids:
            yield ToolCall(
                "evaluate",
                {"listing_id": lid},
                f"Every rule behind {lid} has been read, so score it against the applicant.",
            )
        return f"evaluated {len(listing_ids)} of {found.data['total']} matching listing(s)"

    def _tour(self, listing_ids: list[str], holders: dict[str, list[str]], rule_ids: list[str]) -> Plan:
        """A wide look around the graph: every read-only tool, with multi-hop traversals.

        It follows the spine region -> listing -> document -> section -> rule, then
        steps sideways through practices and funders.
        """
        first = listing_ids[0]
        practice = next(h for h in holders[first] if h.startswith("practice:"))
        program = next(h for h in holders[first] if h.startswith("funding_program:"))
        yield ToolCall("stats", {}, "Orient: how big is the graph and what is it made of?")
        yield ToolCall("aggregate", {"metric": "listings_by_region", "limit": 4})
        yield ToolCall("aggregate", {"metric": "listings_per_funding_program", "limit": 3})
        yield ToolCall("get_node", {"node_id": first})
        docs = yield ToolCall(
            "get_listing_documents",
            {"listing_id": first},
            f"Follow the spine: which document is {first} described in?",
        )
        match docs.data["documents"]:
            case [{"id": document_id}, *_]:
                secs = yield ToolCall("get_sections", {"document_id": document_id})
                yield ToolCall(
                    "get_document_graph",
                    {"document_id": document_id},
                    "Look at the document as a whole: sections, the rules grounded in them, the practices that appear in it.",
                )
                yield ToolCall("read_section", {"section_id": secs.data["sections"][0]["id"]})
            case _:
                pass
        claims = yield ToolCall(
            "get_listing_claims",
            {"listing_id": first},
            "Where does each rule come from? Fetch the source passage behind them.",
        )
        match [c["section_id"] for c in claims.data["claims"] if c["section_id"]]:
            case [section_id, *_]:
                yield ToolCall("read_section", {"section_id": section_id})
            case _:
                pass
        yield ToolCall(
            "get_practice_canonical",
            {"practice_id": practice},
            f"Step sideways to the practice {practice}: how widely is it offered?",
        )
        yield ToolCall("neighbours", {"node_id": practice, "rel": "offers", "direction": "in", "limit": 5})
        yield ToolCall(
            "find_stackability",
            {"listing_id": first, "limit": 5},
            "Could the same practice be funded elsewhere, by a different programme?",
        )
        yield ToolCall("listings_for_program", {"program_id": program, "limit": 5})
        yield ToolCall("practice_programs", {"practice_id": practice, "limit": 5})
        read = yield ToolCall("read_rules", {"node_id": practice})
        match [r["rule_id"] for r in read.data["rules"]]:
            case [rule_id, *_]:
                yield ToolCall("rule_reach", {"rule_id": rule_id, "limit": 3})
                yield ToolCall(
                    "shortest_path",
                    {"source": rule_id, "target": program},
                    "How is this rule connected to the funding programme?",
                )
                yield ToolCall("filter_rules", {"attribute": "region", "op": "in", "limit": 3})
            case _:
                pass
        yield ToolCall("search_text", {"query": "report", "limit": 3})
        if len(listing_ids) > 1:
            yield ToolCall("shared_rules", {"a": listing_ids[0], "b": listing_ids[1], "limit": 5})

    @staticmethod
    def _search_args(view: AgentView) -> dict[str, Any]:
        args: dict[str, Any] = {}
        match view.profile.get("region"):
            case str() as region:
                args["region"] = region
            case _:
                pass
        spec = next(s for s in view.tools if s.name == "find_listings")
        vocabulary = next(p.choices for p in spec.params if p.name == "topics")
        if topics := match_topics(view.question, vocabulary):
            args["topics"] = topics
        return args


class ScriptedPolicy:
    """Replays a fixed list of decisions; used to simulate a misbehaving model in tests."""

    def __init__(self, decisions: Sequence[Decision], summary: str = "script summary") -> None:
        self._decisions = list(decisions)
        self._summary = summary

    def decide(self, view: AgentView) -> Decision:
        step = len(view.observations)
        match step < len(self._decisions):
            case True:
                return self._decisions[step]
            case False:
                return Finish("script exhausted")

    def decompose(self, view: AgentView) -> tuple[str, ...]:
        return ()

    def summarise(self, view: AgentView) -> str:
        return self._summary
