import pytest
from grant_graph.agent import Agent
from grant_graph.constraints import Verdict
from grant_graph.graph import Graph
from conftest import SAMPLE_PROFILE, SAMPLE_QUESTION
from grant_graph.policy import RulePolicy, ScriptedPolicy, ToolCall, match_topics


@pytest.fixture
def graph(sample: Graph) -> Graph:
    return sample


def calls(result) -> list[str]:
    return [e.detail.split("(")[0] for e in result.trace if e.kind != "finish"]


def test_routing_walks_find_open_read_evaluate_in_order(graph: Graph) -> None:
    result = Agent(graph, RulePolicy(), max_iterations=20).run(
        SAMPLE_QUESTION, SAMPLE_PROFILE
    )
    assert (
        calls(result)
        == ["find_listings"]
        + ["get_listing"] * 2
        + ["read_rules"] * 6
        + ["evaluate"] * 2
    )
    assert result.stop_reason == "finished"
    assert (
        result.trace[0].detail
        == "find_listings(region='north', topics=['garden', 'trees'], limit=3)"
    )


def test_shared_rule_holders_are_read_once(graph: Graph) -> None:
    # listing:001 and listing:002 share funding_program:green-streets.
    result = Agent(graph, RulePolicy(), max_iterations=20).run(
        SAMPLE_QUESTION, SAMPLE_PROFILE
    )
    reads = [e.detail for e in result.trace if e.detail.startswith("read_rules")]
    assert len(reads) == len(set(reads)) == 6


def test_region_filter_excludes_out_of_area_listings(graph: Graph) -> None:
    result = Agent(graph, RulePolicy(candidates=10), max_iterations=40).run(
        "anything at all?", SAMPLE_PROFILE
    )
    listed = {a.listing_id for a in result.ranked}
    assert "listing:005" not in listed  # south only
    assert listed == {"listing:001", "listing:002", "listing:003", "listing:004"}


def test_topic_matching_handles_plurals() -> None:
    assert match_topics("Plant TREES and gardens", ["trees", "garden", "arts"]) == [
        "garden",
        "trees",
    ]
    assert match_topics("anything?", ["trees"]) == []


def test_answer_preserves_unknown_and_its_reason(graph: Graph) -> None:
    result = Agent(graph, RulePolicy(), max_iterations=20).run(
        SAMPLE_QUESTION, SAMPLE_PROFILE
    )
    by_id = {a.listing_id: a for a in result.ranked}
    assert by_id["listing:002"].verdict is Verdict.UNKNOWN
    assert by_id["listing:002"].missing_attributes() == ("site_secured",)


def test_grounding_guard_rejects_evaluate_before_rules_are_read(graph: Graph) -> None:
    policy = ScriptedPolicy([ToolCall("evaluate", {"listing_id": "listing:001"})])
    result = Agent(graph, policy, max_iterations=5).run("q", SAMPLE_PROFILE)
    assert result.trace[0].kind == "tool_error"
    assert (
        "read_rules has not been called for: listing:001, practice:tree-planting, funding_program:green-streets"
        in result.trace[0].detail
    )
    assert result.ranked == ()


@pytest.mark.parametrize(
    ("call", "message"),
    [
        (ToolCall("delete_everything", {}), "unknown tool 'delete_everything'"),
        (ToolCall("get_listing", {}), "missing required argument 'listing_id'"),
        (ToolCall("get_listing", {"listing_id": 1}), "'listing_id' must be str"),
        (
            ToolCall("get_listing", {"listing_id": "x", "verbose": True}),
            "unexpected argument(s) verbose",
        ),
        (
            ToolCall("find_listings", {"topics": ["space-travel"]}),
            "unknown topics ['space-travel']",
        ),
        (
            ToolCall("read_rules", {"node_id": "rule:insured"}),
            "is a rule, expected listing or practice or funding_program",
        ),
    ],
)
def test_bad_tool_calls_become_observations_not_crashes(
    graph: Graph, call: ToolCall, message: str
) -> None:
    result = Agent(graph, ScriptedPolicy([call]), max_iterations=3).run("q", SAMPLE_PROFILE)
    assert result.trace[0].kind == "tool_error"
    assert message in result.trace[0].detail
    assert result.stop_reason == "finished"  # the loop carried on to the next decision


def test_budget_exhaustion_reports_what_was_not_assessed(graph: Graph) -> None:
    result = Agent(graph, RulePolicy(), max_iterations=10).run(
        SAMPLE_QUESTION, SAMPLE_PROFILE
    )
    assert result.stop_reason == "budget_exhausted"
    assert [a.listing_id for a in result.ranked] == ["listing:001"]
    assert result.unassessed == ("listing:002",)
    assert "NOT ASSESSED (budget ran out): listing:002" in result.report()


def test_max_iterations_must_be_positive(graph: Graph) -> None:
    with pytest.raises(ValueError):
        Agent(graph, RulePolicy(), max_iterations=0)


@pytest.mark.parametrize(
    ("call", "message"),
    [
        (
            ToolCall("find_listings", {"topics": [{"a": 1}]}),
            "'topics' must contain only str items",
        ),
        (
            ToolCall("find_listings", {"topics": [["trees"]]}),
            "'topics' must contain only str items",
        ),
        (ToolCall("get_listing", None), "arguments must be an object"),  # type: ignore[arg-type]
        (ToolCall("get_listing", ["listing:001"]), "arguments must be an object"),  # type: ignore[arg-type]
        (ToolCall(["x"], {}), "tool name must be str"),  # type: ignore[arg-type]
        (ToolCall("get_listing", {1: "x"}), "unexpected argument(s) 1"),  # type: ignore[dict-item]
    ],
)
def test_malformed_arguments_do_not_escape_the_loop(
    graph: Graph, call: ToolCall, message: str
) -> None:
    result = Agent(graph, ScriptedPolicy([call]), max_iterations=3).run("q", SAMPLE_PROFILE)
    assert result.trace[0].kind == "tool_error"
    assert message in result.trace[0].detail
    assert result.stop_reason == "finished"


def test_unassessed_accumulates_across_searches_and_label_matches_reason(
    graph: Graph,
) -> None:
    policy = ScriptedPolicy(
        [
            ToolCall("find_listings", {"topics": ["trees"]}),
            ToolCall("find_listings", {"topics": ["repair"]}),
        ]
    )
    result = Agent(graph, policy, max_iterations=5).run("q", SAMPLE_PROFILE)
    assert result.stop_reason == "finished"
    assert set(result.unassessed) == {
        "listing:001",
        "listing:004",
        "listing:005",
    }
    report = result.report()
    assert "NOT ASSESSED (found but never evaluated)" in report
    assert "budget ran out" not in report
