"""End to end over the recorded fixtures, including the sad paths."""

from conftest import FIXTURES

from citeheal.cli import load_requests, main, run_pass
from citeheal.models import Tier


def test_demo_resolves_every_request_but_the_dead_one(tmp_path):
    results = run_pass(FIXTURES, tmp_path / "store", 1.0, "t")
    assert sum(r.resolved for r in results) == len(results) - 1
    tiers = [r.tier for r in results]
    assert tiers[:5] == [Tier.DIRECT, Tier.PARSE, Tier.SEARCH, Tier.REROUTE, None]


def test_second_pass_reuses_persisted_parsers(tmp_path, capsys):
    store = tmp_path / "store"
    run_pass(FIXTURES, store, 1.0, "one")
    first = capsys.readouterr().out
    run_pass(FIXTURES, store, 1.0, "two")
    second = capsys.readouterr().out
    assert "'write_parser': 7" in first and "'write_parser': 2" in second
    assert {p.stem for p in store.glob("*.py")} == {"beta", "gamma", "epsilon"}


def test_unhealable_source_is_not_persisted(tmp_path):
    run_pass(FIXTURES, tmp_path / "store", 1.0, "t")
    assert not (tmp_path / "store" / "delta.py").exists()


def test_cli_runs_and_reports(tmp_path, capsys):
    assert (
        main(
            ["demo", "--fixtures", str(FIXTURES), "--store", str(tmp_path / "s"), "--timeout", "1"]
        )
        == 0
    )
    assert "resolved 11/12" in capsys.readouterr().out


def test_scenario_loader_hands_siblings_to_the_healer():
    requests = load_requests(FIXTURES)
    beta = next(r for r in requests if r.source_id == "beta")
    assert len(beta.sibling_blocks) == 2 and beta.block not in beta.sibling_blocks
