"""The typed event stream the agent emits and the explorer replays."""

from __future__ import annotations

from conftest import SMALL_PROFILE
from grant_graph.agent import Agent
from grant_graph.events import Answer, CallEvent, Context, Decompose, Phase, ResultEvent, Thought, to_dict
from grant_graph.graph import Graph
from grant_graph.policy import RulePolicy, ScriptedPolicy, ToolCall

QUESTION = "Which trees grants are open in the north?"


def run(graph: Graph, policy=None, cap: int = 20):
    return Agent(graph, policy or RulePolicy(candidates=2), max_iterations=cap).run(QUESTION, SMALL_PROFILE)


def test_stream_opens_with_a_plan_and_closes_with_a_cited_answer(small: Graph) -> None:
    events = run(small).events
    assert isinstance(events[0], Decompose) and len(events[0].sub_questions) == 3
    assert isinstance(events[-1], Answer)
    assert isinstance(events[-2], Phase) and events[-2].name == "answer"
    cited = events[-1].cited_nodes
    assert cited and all(small.has(c) for c in cited)
    assert cited[0].startswith("listing:")


def test_every_call_is_followed_by_a_result_and_a_context(small: Graph) -> None:
    events = run(small).events
    for i, e in enumerate(events):
        if isinstance(e, CallEvent):
            assert isinstance(events[i + 1], ResultEvent) and events[i + 1].tool == e.tool
            assert isinstance(events[i + 2], Context)


def test_context_survivors_never_exceed_candidates_and_touched_only_grows(small: Graph) -> None:
    contexts = [e for e in run(small).events if isinstance(e, Context)]
    touched = [c.touched_count for c in contexts]
    assert touched == sorted(touched) and touched[-1] > touched[0]
    assert max(c.survivors for c in contexts) == 2


def test_thoughts_come_before_the_call_they_explain(small: Graph) -> None:
    events = run(small).events
    first_call = next(i for i, e in enumerate(events) if isinstance(e, CallEvent))
    assert isinstance(events[first_call - 1], Thought)
    assert events[first_call].tool == "find_listings"


def test_a_failed_call_is_an_error_result_not_an_exception(small: Graph) -> None:
    policy = ScriptedPolicy([ToolCall("evaluate", {"listing_id": "listing:00001"})])
    events = run(small, policy, cap=3).events
    result = next(e for e in events if isinstance(e, ResultEvent))
    assert not result.ok and result.summary.startswith("error returned to the model")


def test_events_serialise_with_a_type_tag(small: Graph) -> None:
    for e in run(small).events:
        d = to_dict(e)
        assert d["type"] == e.type
