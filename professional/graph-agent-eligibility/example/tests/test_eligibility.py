import pytest
from grant_graph.constraints import Verdict
from grant_graph.eligibility import assess, rank
from grant_graph.graph import Graph
from conftest import SAMPLE_PROFILE, SAMPLE_QUESTION


@pytest.fixture
def graph(sample: Graph) -> Graph:
    return sample


def test_sample_verdicts(graph: Graph) -> None:
    verdicts = {
        lid: assess(graph, lid, SAMPLE_PROFILE).verdict
        for lid in ("listing:001", "listing:002", "listing:003")
    }
    assert verdicts == {
        "listing:001": Verdict.PASS,
        "listing:002": Verdict.UNKNOWN,
        "listing:003": Verdict.FAIL,
    }


def test_rules_come_from_both_activity_and_programmes(graph: Graph) -> None:
    sources = {
        f.constraint.source
        for f in assess(graph, "listing:002", SAMPLE_PROFILE).findings
    }
    assert sources == {
        "practice:community-garden",
        "funding_program:green-streets",
        "funding_program:small-grants",
    }


def test_removing_data_never_turns_pass_into_fail(graph: Graph) -> None:
    """Unknown propagation: dropping any single attribute can only move PASS to UNKNOWN."""
    for attribute in SAMPLE_PROFILE:
        profile = {k: v for k, v in SAMPLE_PROFILE.items() if k != attribute}
        verdict = assess(graph, "listing:001", profile).verdict
        assert verdict in (Verdict.PASS, Verdict.UNKNOWN), attribute


def test_empty_profile_is_unknown_everywhere_with_a_question_list(graph: Graph) -> None:
    a = assess(graph, "listing:001", {})
    assert a.verdict is Verdict.UNKNOWN
    assert a.missing_attributes() == (
        "has_insurance",
        "org_type",
        "region",
        "volunteers",
    )


def test_known_fail_dominates_unknowns(graph: Graph) -> None:
    a = assess(graph, "listing:003", SAMPLE_PROFILE)
    assert a.verdict is Verdict.FAIL
    assert (
        len(a.with_verdict(Verdict.UNKNOWN)) == 1
    )  # still reported, so the explanation is complete


def test_supplying_the_missing_attribute_resolves_unknown(graph: Graph) -> None:
    assert (
        assess(graph, "listing:002", SAMPLE_PROFILE | {"site_secured": True}).verdict
        is Verdict.PASS
    )
    assert (
        assess(graph, "listing:002", SAMPLE_PROFILE | {"site_secured": False}).verdict
        is Verdict.FAIL
    )


def test_explanation_names_rule_source_and_next_question(graph: Graph) -> None:
    text = assess(graph, "listing:002", SAMPLE_PROFILE).explain()
    assert "UNKNOWN" in text
    assert "[?] Has secured a site <- practice:community-garden" in text
    assert "to decide, ask for: site_secured" in text


def test_rank_orders_pass_then_unknown_then_fail(graph: Graph) -> None:
    ranked = rank(
        assess(graph, lid, SAMPLE_PROFILE)
        for lid in ("listing:003", "listing:002", "listing:004")
    )
    assert [a.listing_id for a in ranked] == [
        "listing:004",
        "listing:002",
        "listing:003",
    ]
