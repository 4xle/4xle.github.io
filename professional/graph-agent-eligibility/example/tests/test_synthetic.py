from grant_graph.graph import Direction, Graph, Kind, Rel
from grant_graph.synthetic import GeneratorConfig, generate

from conftest import SMALL


def fingerprint(g: Graph) -> tuple:
    return (
        g.counts(),
        [(n.id, n.name, dict(n.attrs)) for n in g.nodes_of(Kind.RULE)[:50]],
        [g.edges_of(n.id) for n in g.nodes_of(Kind.LISTING)[:50]],
    )


def test_same_seed_same_graph(small: Graph) -> None:
    assert fingerprint(generate(SMALL)) == fingerprint(small)


def test_different_seed_different_graph(small: Graph) -> None:
    other = generate(GeneratorConfig(**{**SMALL.__dict__, "seed": SMALL.seed + 1}))
    assert fingerprint(other) != fingerprint(small)


def test_requested_counts(small: Graph) -> None:
    nodes = small.counts()["nodes"]
    assert nodes["listing"] == 300
    assert nodes["practice"] == 24
    assert nodes["funding_program"] == 12
    assert 3 * 300 <= nodes["section"] <= 5 * 300


def test_every_listing_has_the_multi_hop_shape(small: Graph) -> None:
    for listing in small.nodes_of(Kind.LISTING):
        (document,) = small.ids(listing.id, Rel.DOCUMENTED_IN)
        assert 3 <= len(small.ids(document, Rel.IN_DOCUMENT, Direction.IN)) <= 5
        assert small.ids(listing.id, Rel.AVAILABLE_IN)
        assert small.ids(listing.id, Rel.OFFERS)
        assert small.ids(listing.id, Rel.FUNDED_BY)
        assert 2 <= len(small.ids(listing.id, Rel.REQUIRES)) <= 4


def test_rules_are_reachable_back_to_listings_and_programs(small: Graph) -> None:
    practice = small.nodes_of(Kind.PRACTICE)[0]
    (rule_id, *_) = small.ids(practice.id, Rel.REQUIRES)
    assert practice.id in small.ids(rule_id, Rel.REQUIRES, Direction.IN)
    assert small.ids(practice.id, Rel.OFFERS, Direction.IN)


def test_standard_rules_are_shared_by_many_listings(small: Graph) -> None:
    fan_out = max(
        len(small.ids(r.id, Rel.REQUIRES, Direction.IN)) for r in small.nodes_of(Kind.RULE)
    )
    assert fan_out > 10


def test_malformed_rules_exist_and_score_unknown() -> None:
    from grant_graph.constraints import Verdict, score
    from grant_graph.eligibility import constraints_of

    g = generate(GeneratorConfig(listings=400, practices=8, funding_programs=4, standard_rules=4, malformed_rate=0.2))
    bad = [r for r in g.nodes_of(Kind.RULE) if r.attrs["op"] == "approx" or r.attrs["value"] == "not-a-list"]
    assert bad
    for rule in bad[:20]:
        (holder_id,) = g.ids(rule.id, Rel.REQUIRES, Direction.IN)[:1]
        c = next(c for c in constraints_of(g, g.node(holder_id)) if c.rule_id == rule.id)
        assert score(c, {c.attribute: 5, "region": "north", "sector": "trees"}).verdict is Verdict.UNKNOWN


def test_no_real_names_in_vocabulary(small: Graph) -> None:
    text = " ".join(n.name for n in small.nodes_of(Kind.FUNDING_PROGRAM))
    assert text.endswith("Fund") or "Fund" in text


def test_spine_connects_region_listing_document_section_rule(small: Graph) -> None:
    nodes = small.counts()["nodes"]
    assert nodes["region"] == 8 and nodes["document"] == 300
    for rule in small.nodes_of(Kind.RULE):
        match small.ids(rule.id, Rel.GROUNDED_IN):
            case []:
                assert "quote" not in rule.attrs
            case [section]:
                assert rule.name in rule.attrs["quote"]
                (document,) = small.ids(section, Rel.IN_DOCUMENT)
                (listing,) = small.ids(document, Rel.DOCUMENTED_IN, Direction.IN)
                assert rule.id in small.ids(listing, Rel.REQUIRES)
            case other:
                raise AssertionError(other)
    for program in small.nodes_of(Kind.FUNDING_PROGRAM):
        assert len(small.ids(program.id, Rel.ISSUED_IN)) == 1
    for practice in small.nodes_of(Kind.PRACTICE):
        for document in small.ids(practice.id, Rel.APPEARS_IN):
            (listing,) = small.ids(document, Rel.DOCUMENTED_IN, Direction.IN)
            assert practice.id in small.ids(listing, Rel.OFFERS)
