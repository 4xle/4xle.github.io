import pytest
from grant_graph.graph import Direction, Graph, Kind, Rel
from grant_graph.tools import GraphTools

from conftest import SMALL_PROFILE

LID = "listing:00010"


@pytest.fixture
def tools(small: Graph) -> GraphTools:
    return GraphTools(small, SMALL_PROFILE)


def facts(tools: GraphTools) -> dict:
    return tools.call("get_listing", {"listing_id": LID}).data


def test_there_are_twenty_three_tools(tools: GraphTools) -> None:
    names = [s.name for s in tools.specs()]
    assert len(names) == len(frozenset(names)) == 23


def test_every_tool_succeeds_on_valid_arguments(tools: GraphTools) -> None:
    f = facts(tools)
    practice, program = f["practice" "s"][0], f["funding_programs"][0]
    for node in f["rule_holders"]:
        assert tools.call("read_rules", {"node_id": node}).ok
    rule = tools.call("read_rules", {"node_id": practice}).data["rules"][0]["rule_id"]
    calls = {
        "stats": {},
        "get_node": {"node_id": LID},
        "neighbours": {"node_id": practice, "rel": "offers", "direction": "in"},
        "find_listings": {"region": "north", "topics": ["trees"]},
        "get_listing": {"listing_id": LID},
        "get_listing_documents": {"listing_id": LID},
        "get_sections": {"document_id": f"document:{LID[-5:]}"},
        "get_document_graph": {"document_id": f"document:{LID[-5:]}"},
        "get_listing_claims": {"listing_id": LID},
        "get_practice_canonical": {"practice_id": practice},
        "find_stackability": {"listing_id": LID},
        "read_section": {"section_id": f"section:{LID[-5:]}:0"},
        "search_text": {"query": "report"},
        "read_rules": {"node_id": LID},
        "filter_rules": {"attribute": "region"},
        "aggregate": {"metric": "listings_by_topic"},
        "listings_for_practice": {"practice_id": practice},
        "listings_for_program": {"program_id": program},
        "practice_programs": {"practice_id": practice},
        "rule_reach": {"rule_id": rule},
        "shortest_path": {"source": rule, "target": program},
        "shared_rules": {"a": LID, "b": "listing:00011"},
        "evaluate": {"listing_id": LID},
    }
    assert set(calls) == {s.name for s in tools.specs()}
    for name, args in calls.items():
        result = tools.call(name, args)
        assert result.ok, (name, result.error)


def test_find_listings_reports_total_beyond_the_page(tools: GraphTools) -> None:
    data = tools.call("find_listings", {"region": "north", "limit": 3}).data
    assert len(data["listings"]) == 3
    assert data["total"] > 3


def test_get_node_hides_section_bodies_but_read_section_returns_them(tools: GraphTools) -> None:
    sid = f"section:{LID[-5:]}:0"
    assert "body" not in tools.call("get_node", {"node_id": sid}).data["attrs"]
    assert tools.call("read_section", {"section_id": sid}).data["body"]


def test_search_text_finds_what_read_section_shows(tools: GraphTools) -> None:
    hits = tools.call("search_text", {"query": "outcomes", "limit": 5}).data
    assert hits["total"] >= 1 and len(hits["section_ids"]) == 5


def test_rule_reach_walks_rule_to_practice_to_listing_to_program(tools: GraphTools, small: Graph) -> None:
    practice = small.nodes_of(Kind.PRACTICE)[0]
    rule = small.ids(practice.id, Rel.REQUIRES)[0]
    data = tools.call("rule_reach", {"rule_id": rule}).data
    assert data["holders"] >= 1 and data["listings"] >= 1 and data["funding_programs"]


def test_shortest_path_reports_hops_and_respects_depth(tools: GraphTools, small: Graph) -> None:
    practice = small.nodes_of(Kind.PRACTICE)[0]
    rule = small.ids(practice.id, Rel.REQUIRES)[0]
    far = small.nodes_of(Kind.FUNDING_PROGRAM)[3].id
    found = tools.call("shortest_path", {"source": rule, "target": far}).data
    assert found["found"] and found["hops"] >= 3
    capped = tools.call("shortest_path", {"source": rule, "target": far, "max_depth": 1}).data
    assert capped["found"] is False


def test_guard_refuses_evaluate_until_every_holder_is_read(tools: GraphTools) -> None:
    holders = facts(tools)["rule_holders"]
    assert len(holders) >= 3
    for node in holders[:-1]:
        tools.call("read_rules", {"node_id": node})
        assert not tools.call("evaluate", {"listing_id": LID}).ok
    tools.call("read_rules", {"node_id": holders[-1]})
    assert tools.call("evaluate", {"listing_id": LID}).ok


BAD_CALLS = [
    ("delete_everything", {}, "unknown tool"),
    ("get_node", {}, "missing required argument 'node_id'"),
    ("get_node", {"node_id": 7}, "'node_id' must be str"),
    ("get_node", {"node_id": True}, "'node_id' must be str, got bool"),
    ("get_node", {"node_id": "x" * 65}, "longer than 64"),
    ("get_node", {"node_id": "nope"}, "unknown node id"),
    ("get_node", {"node_id": LID, "extra": 1}, "unexpected argument(s) extra"),
    ("search_text", {"query": "a", "limit": 0}, "between 1 and 50"),
    ("search_text", {"query": "a", "limit": 51}, "between 1 and 50"),
    ("search_text", {"query": "a", "limit": True}, "must be int, got bool"),
    ("search_text", {"query": "a", "limit": "5"}, "must be int, got str"),
    ("search_text", {"query": "q" * 81}, "longer than 80"),
    ("neighbours", {"node_id": LID, "rel": "owns"}, "unknown value 'owns'"),
    ("neighbours", {"node_id": LID, "rel": "offers", "direction": "sideways"}, "unknown value 'sideways'"),
    ("aggregate", {"metric": "everything"}, "unknown value 'everything'"),
    ("find_listings", {"region": "atlantis"}, "unknown value 'atlantis'"),
    ("find_listings", {"topics": ["trees"] * 9}, "more than 8 items"),
    ("find_listings", {"topics": [1]}, "only str items"),
    ("find_listings", {"topics": ["warp-drive"]}, "unknown topics ['warp-drive']"),
    ("get_listing", {"listing_id": "practice:0001"}, "is a practice, expected listing"),
    ("read_section", {"section_id": LID}, "is a listing, expected section"),
    ("rule_reach", {"rule_id": LID}, "is a listing, expected rule"),
    ("shortest_path", {"source": LID, "target": "nope"}, "unknown node id"),
    ("shortest_path", {"source": LID, "target": LID, "max_depth": 99}, "between 1 and 8"),
]


@pytest.mark.parametrize(("name", "args", "message"), BAD_CALLS)
def test_bad_calls_return_errors_instead_of_raising(
    tools: GraphTools, name: str, args: dict, message: str
) -> None:
    result = tools.call(name, args)
    assert not result.ok
    assert message in result.error


@pytest.mark.parametrize(
    ("name", "args", "message"),
    [
        (["x"], {}, "tool name must be str"),
        ("stats", None, "arguments must be an object"),
        ("stats", ["a"], "arguments must be an object"),
        ("stats", {1: "x"}, "unexpected argument(s) 1"),
    ],
)
def test_malformed_envelopes(tools: GraphTools, name, args, message: str) -> None:
    result = tools.call(name, args)
    assert not result.ok and message in result.error


def test_spine_tools_walk_listing_to_document_to_section_to_rule(tools: GraphTools) -> None:
    docs = tools.call("get_listing_documents", {"listing_id": LID}).data["documents"]
    assert [d["id"] for d in docs] == [f"document:{LID[-5:]}"]
    sections = tools.call("get_sections", {"document_id": docs[0]["id"]}).data["sections"]
    assert docs[0]["sections"] == len(sections) >= 3
    graph = tools.call("get_document_graph", {"document_id": docs[0]["id"]}).data
    assert graph["listing_id"] == LID
    assert graph["sections"] == [s["id"] for s in sections]
    assert graph["claims"] and graph["practices"]
    claims = tools.call("get_listing_claims", {"listing_id": LID}).data["claims"]
    grounded = [c for c in claims if c["section_id"]]
    assert grounded
    for c in grounded:
        assert c["section_id"] in graph["sections"]
        assert c["document_id"] == docs[0]["id"]
        assert c["quote"] and c["text"] in c["quote"]


def test_claims_do_not_satisfy_the_grounding_guard(tools: GraphTools) -> None:
    tools.call("get_listing_claims", {"listing_id": LID})
    result = tools.call("evaluate", {"listing_id": LID})
    assert not result.ok and "read_rules has not been called" in result.error


def test_practice_canonical_counts_match_the_graph(tools: GraphTools, small: Graph) -> None:
    practice = tools.call("get_listing", {"listing_id": LID}).data["practices"][0]
    data = tools.call("get_practice_canonical", {"practice_id": practice}).data
    assert data["listing_count"] == len(small.ids(practice, Rel.OFFERS, Direction.IN))
    assert data["document_count"] == len(small.ids(practice, Rel.APPEARS_IN))
    assert data["rules"]


def test_find_stackability_excludes_listings_sharing_a_funder(tools: GraphTools, small: Graph) -> None:
    mine = set(small.ids(LID, Rel.FUNDED_BY))
    data = tools.call("find_stackability", {"listing_id": LID, "limit": 50}).data
    assert data["options"]
    for option in data["options"]:
        assert option["listing_id"] != LID
        assert not mine & set(option["funding_programs"])
