"""Agent behaviour on the 300-listing generated graph, plus one marked production-scale test."""

import pytest
from grant_graph.agent import DEFAULT_MAX_ITERATIONS, Agent
from grant_graph.graph import Graph
from grant_graph.policy import Finish, RulePolicy, ScriptedPolicy, ToolCall
from grant_graph.synthetic import GeneratorConfig, generate

from conftest import SMALL_PROFILE

Q = "Which grants could we apply for to plant trees and restore wildlife habitat?"


def test_default_cap_is_fourteen() -> None:
    assert DEFAULT_MAX_ITERATIONS == 14


def test_two_candidates_finish_inside_the_cap(small: Graph) -> None:
    result = Agent(small, RulePolicy(candidates=2)).run(Q, SMALL_PROFILE)
    assert result.stop_reason == "finished"
    assert len(result.ranked) == 2
    assert result.matched is not None and result.matched > 2
    assert "search matched" in result.report()


def test_hitting_the_cap_triggers_a_no_tools_synthesis_step(small: Graph) -> None:
    result = Agent(small, RulePolicy(candidates=3)).run(Q, SMALL_PROFILE)
    kinds = [e.kind for e in result.trace]
    assert result.stop_reason == "budget_exhausted"
    assert kinds.count("synthesis") == 1 and kinds[-1] == "synthesis"
    assert len(kinds) == DEFAULT_MAX_ITERATIONS + 1
    assert result.unassessed  # honest about what was not scored
    assert "NOT ASSESSED (budget ran out)" in result.report()


def test_synthesis_view_offers_no_tools(small: Graph) -> None:
    seen = []

    class Spy(ScriptedPolicy):
        def summarise(self, view):
            seen.append(view.tools)
            return "done"

    Agent(small, Spy([ToolCall("stats")] * 5), max_iterations=3).run(Q, SMALL_PROFILE)
    assert seen == [()]


def test_finishing_early_skips_synthesis(small: Graph) -> None:
    result = Agent(small, ScriptedPolicy([Finish("nothing to do")])).run(Q, SMALL_PROFILE)
    assert [e.kind for e in result.trace] == ["finish"]


def test_tour_uses_every_read_only_tool_but_one_per_kind_of_question(small: Graph) -> None:
    result = Agent(small, RulePolicy(candidates=2, explore=True), max_iterations=40).run(Q, SMALL_PROFILE)
    used = {e.detail.split("(")[0] for e in result.trace if e.kind == "tool_call"}
    assert len(used) >= 17
    assert result.stop_reason == "finished"
    assert not [e for e in result.trace if e.kind == "tool_error"]


def test_policy_recovers_from_a_refused_evaluate(small: Graph) -> None:
    policy = ScriptedPolicy([ToolCall("evaluate", {"listing_id": "listing:00001"}), Finish("gave up")])
    result = Agent(small, policy).run(Q, SMALL_PROFILE)
    assert [e.kind for e in result.trace] == ["tool_error", "finish"]


@pytest.mark.scale
def test_production_scale_graph_and_walk() -> None:
    graph = generate(GeneratorConfig.production())
    counts = graph.counts()
    nodes, edges = sum(counts["nodes"].values()), sum(counts["edges"].values())
    assert abs(nodes / 1_143_751 - 1) < 0.03
    assert abs(edges / 1_315_550 - 1) < 0.03
    assert 1.10 < edges / nodes < 1.20
    result = Agent(graph, RulePolicy(candidates=2, explore=True), max_iterations=40).run(Q, SMALL_PROFILE)
    assert result.stop_reason == "finished"
    assert result.matched and result.matched > 100
    assert len(result.ranked) == 2
    assert not [e for e in result.trace if e.kind == "tool_error"]
