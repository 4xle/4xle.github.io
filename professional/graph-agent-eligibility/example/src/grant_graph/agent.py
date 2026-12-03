"""The agent loop: ask the policy for a decision, run the tool, record the observation.

The loop owns the things a model must not: a hard iteration cap, a trace of every
call, a final no-tools synthesis step when the cap is hit, and a final answer that
is honest about what was and was not assessed.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from grant_graph.constraints import Verdict
from grant_graph.eligibility import Assessment, rank
from grant_graph.events import (
    MAX_NODE_IDS,
    Answer,
    CallEvent,
    Context,
    Decompose,
    Event,
    Phase,
    ResultEvent,
    Thought,
    node_ids_in,
    phase_of,
    summarise_result,
)
from grant_graph.graph import Graph
from grant_graph.policy import AgentView, Finish, Observation, Policy, ToolCall
from grant_graph.tools import GraphTools, ToolResult

DEFAULT_MAX_ITERATIONS = 14

StopReason = Literal["finished", "budget_exhausted"]


@dataclass(frozen=True)
class TraceEvent:
    step: int
    kind: Literal["tool_call", "tool_error", "finish", "synthesis"]
    detail: str


@dataclass(frozen=True)
class AgentResult:
    question: str
    ranked: tuple[Assessment, ...]
    unassessed: tuple[str, ...]  # listings found by any search but never scored
    matched: int | None  # total listings the latest search matched (it returns only a page)
    stop_reason: StopReason
    summary: str
    trace: tuple[TraceEvent, ...]
    events: tuple[Event, ...] = ()  # the typed stream the explorer replays

    def report(self) -> str:
        parts = [
            f"Q: {self.question}",
            f"stopped: {self.stop_reason} after {len(self.trace)} event(s)",
        ]
        match self.matched:
            case None:
                pass
            case total:
                parts.append(f"search matched {total} listing(s); {len(self.ranked)} assessed")
        parts += ["", *(a.explain() + "\n" for a in self.ranked)]
        if self.unassessed:
            why = (
                "budget ran out"
                if self.stop_reason == "budget_exhausted"
                else "found but never evaluated"
            )
            parts.append(f"NOT ASSESSED ({why}): {', '.join(self.unassessed)}")
        parts.append(f"summary: {self.summary}")
        return "\n".join(parts).rstrip()


class Agent:
    def __init__(
        self, graph: Graph, policy: Policy, max_iterations: int = DEFAULT_MAX_ITERATIONS
    ) -> None:
        if max_iterations < 1:
            raise ValueError("max_iterations must be at least 1")
        self._graph = graph
        self._policy = policy
        self._max_iterations = max_iterations

    def run(self, question: str, profile: Mapping[str, Any]) -> AgentResult:
        tools = GraphTools(self._graph, profile)
        observations: list[Observation] = []
        trace: list[TraceEvent] = []
        stream = _Stream(self._graph)
        stop: StopReason = "budget_exhausted"
        summary = ""

        opening = AgentView(question, profile, tools.specs(), ())
        if sub_questions := self._policy.decompose(opening):
            stream.add(Decompose(tuple(sub_questions)))

        for step in range(1, self._max_iterations + 1):
            view = AgentView(question, profile, tools.specs(), tuple(observations))
            match self._policy.decide(view):
                case Finish(rationale):
                    trace.append(TraceEvent(step, "finish", rationale))
                    stop, summary = "finished", rationale
                    break
                case ToolCall(tool, args, thought) as call:
                    stream.phase(phase_of(tool))
                    if thought:
                        stream.add(Thought(thought))
                    stream.call(call)
                    result = tools.call(tool, args)
                    observations.append(Observation(call, result))
                    trace.append(_event(step, call, result))
                    stream.result(call, result)

        if stop == "budget_exhausted":
            # Final synthesis: one more policy call with no tools offered, so it can only answer.
            final = AgentView(question, profile, (), tuple(observations))
            summary = self._policy.summarise(final)
            trace.append(TraceEvent(self._max_iterations + 1, "synthesis", summary))

        answer = _answer(question, observations, stop, summary, trace)
        stream.phase("answer")
        stream.add(_answer_event(answer))
        return dataclasses.replace(answer, events=tuple(stream.events))


class _Stream:
    """Builds the event list and tracks what the Context event reports."""

    def __init__(self, graph: Graph) -> None:
        self._graph = graph
        self.events: list[Event] = []
        self._phase = ""
        self._touched: dict[str, None] = {}
        self._candidates: dict[str, None] = {}
        self._failed: set[str] = set()

    def add(self, event: Event) -> None:
        self.events.append(event)

    def phase(self, name: str) -> None:
        if name != self._phase:
            self._phase = name
            self.add(Phase(name))

    def call(self, call: ToolCall) -> None:
        ids = tuple(dict.fromkeys(node_ids_in(call.args, self._graph)))
        self._touched.update(dict.fromkeys(ids))
        self.add(CallEvent(call.tool, dict(call.args) if isinstance(call.args, Mapping) else {}, ids))

    def result(self, call: ToolCall, result: ToolResult) -> None:
        ids = tuple(dict.fromkeys(node_ids_in(result.data, self._graph)))
        self._touched.update(dict.fromkeys(ids))
        summary = summarise_result(call.tool, result.ok, result.data, result.error)
        verdict = ""
        if call.tool == "evaluate" and result.ok:
            verdict = result.data["assessment"].verdict.value
        self.add(ResultEvent(call.tool, result.ok, summary, ids[:MAX_NODE_IDS], len(ids), verdict))
        match (call.tool, result.ok):
            case ("find_listings", True):
                self._candidates.update(dict.fromkeys(i["id"] for i in result.data["listings"]))
            case ("evaluate", True):
                a = result.data["assessment"]
                if a.verdict is Verdict.FAIL:
                    self._failed.add(a.listing_id)
            case _:
                pass
        survivors = sum(1 for c in self._candidates if c not in self._failed)
        self.add(Context(survivors, len(self._touched)))


def _answer_event(result: AgentResult) -> Answer:
    lines = [f"**{result.summary}**", ""]
    cited: dict[str, None] = {}
    for a in result.ranked:
        lines.append(f"- {a.listing_name} ({a.listing_id}): {a.verdict.value.upper()}")
        cited[a.listing_id] = None
    for a in result.ranked:
        for verdict in (Verdict.FAIL, Verdict.UNKNOWN):
            cited.update(dict.fromkeys(f.constraint.rule_id for f in a.with_verdict(verdict)))
    if result.unassessed:
        lines += ["", f"Not assessed: {', '.join(result.unassessed)}"]
    return Answer("\n".join(lines), tuple(cited)[:MAX_NODE_IDS])


def _event(step: int, call: ToolCall, result: ToolResult) -> TraceEvent:
    shown = call.args.items() if isinstance(call.args, Mapping) else []
    label = f"{call.tool}({', '.join(f'{k}={v!r}' for k, v in shown)})"
    match result.ok:
        case True:
            return TraceEvent(step, "tool_call", label)
        case False:
            return TraceEvent(step, "tool_error", f"{label}: {result.error}")


def _answer(
    question: str,
    observations: list[Observation],
    stop: StopReason,
    summary: str,
    trace: list[TraceEvent],
) -> AgentResult:
    assessments: dict[str, Assessment] = {}
    found: dict[str, None] = {}
    matched: int | None = None
    for o in observations:
        match o:
            case Observation(ToolCall("find_listings"), ToolResult(ok=True, data=data)):
                found.update(dict.fromkeys(item["id"] for item in data["listings"]))
                matched = data["total"]
            case Observation(ToolCall("evaluate"), ToolResult(ok=True, data=data)):
                a = data["assessment"]
                assessments[a.listing_id] = a
            case _:
                pass
    return AgentResult(
        question=question,
        ranked=tuple(rank(assessments.values())),
        unassessed=tuple(i for i in found if i not in assessments),
        matched=matched,
        stop_reason=stop,
        summary=summary,
        trace=tuple(trace),
    )
