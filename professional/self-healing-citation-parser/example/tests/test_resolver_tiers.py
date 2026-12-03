"""Tiers fall through in order, and 404s are re-routed."""

from conftest import block

from citeheal.models import ResolveRequest, Tier
from citeheal.resolver import reroute_candidates

ALPHA = block("alpha_2")  # bracket format: a built-in parser handles it


def request(key: str, url: str | None = None) -> ResolveRequest:
    return ResolveRequest("alpha", key, ALPHA, url)


def test_direct_success_touches_nothing_else(make_stack):
    stack = make_stack(pages={"https://x.test/a": 200})
    result = stack.resolver.resolve(request("1", "https://x.test/a"))
    assert result.tier is Tier.DIRECT
    assert stack.fetcher.calls == ["https://x.test/a"]
    assert stack.search.calls == []
    assert stack.llm.calls == []


def test_falls_from_direct_to_parse(make_stack):
    stack = make_stack(pages={"https://docs.example/seed-storage": 200})
    result = stack.resolver.resolve(request("1", "https://stale.test/gone"))
    assert result.tier is Tier.PARSE
    assert [a.tier for a in result.trail] == [Tier.DIRECT, Tier.PARSE]
    assert stack.search.calls == []


def test_falls_from_parse_to_search(make_stack):
    stack = make_stack(
        pages={"https://elsewhere.test/seed": 200},
        search={"Seed storage guide": ["https://elsewhere.test/seed"]},
    )
    result = stack.resolver.resolve(request("1"))
    assert result.tier is Tier.SEARCH
    assert [a.tier for a in result.trail] == [Tier.PARSE, Tier.SEARCH]
    assert stack.search.calls == ["Seed storage guide"]


def test_search_skips_urls_already_known_dead(make_stack):
    stack = make_stack(search={"Seed storage guide": ["https://docs.example/seed-storage"]})
    stack.resolver.resolve(request("1"))
    assert stack.fetcher.calls.count("https://docs.example/seed-storage") == 1


def test_reroute_to_archive_when_everything_else_fails(make_stack):
    archived = "https://archive.example/http://notes.invalid/compost"
    stack = make_stack(pages={archived: 200})
    result = stack.resolver.resolve(request("2"))
    assert result.tier is Tier.REROUTE
    assert result.url == archived
    tiers = [a.tier for a in result.trail]
    assert tiers == sorted(tiers, key=list(Tier).index)  # tiers were tried in declared order


def test_reroute_tries_https_before_archive(make_stack):
    upgraded = "https://notes.invalid/compost"
    stack = make_stack(pages={upgraded: 200})
    result = stack.resolver.resolve(request("2"))
    assert result.url == upgraded
    assert result.tier is Tier.REROUTE


def test_410_is_treated_like_404(make_stack):
    stack = make_stack(pages={"https://docs.example/seed-storage": 410})
    result = stack.resolver.resolve(request("1"))
    assert not result.resolved
    assert "https://docs.example/seed-storage" in stack.fetcher.calls


def test_server_error_is_not_rerouted(make_stack):
    stack = make_stack(pages={"https://docs.example/seed-storage": 503})
    result = stack.resolver.resolve(request("1"))
    assert not result.resolved
    assert not any("archive.example" in call for call in stack.fetcher.calls)


def test_unresolved_when_all_tiers_fail(make_stack):
    result = make_stack().resolver.resolve(request("3"))
    assert result.url is None and result.tier is None
    assert result.trail  # the attempts are kept, so a failure can be explained


def test_unknown_key_falls_through_without_searching(make_stack):
    stack = make_stack()
    result = stack.resolver.resolve(request("99"))
    assert not result.resolved
    assert stack.search.calls == []


def test_reroute_candidates_pure():
    assert reroute_candidates("https://a.test/x", "https://arc.test/") == [
        "https://arc.test/https://a.test/x"
    ]
    assert reroute_candidates("http://a.test/x", "https://arc.test/")[0] == "https://a.test/x"
