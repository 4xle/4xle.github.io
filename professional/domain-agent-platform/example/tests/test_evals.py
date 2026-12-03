import pytest

from domainagent.ab import run_ab, verdict_on_ablation
from domainagent.cli import EXIT_ERROR, EXIT_OK, EXIT_REGRESSION, main
from domainagent.evals import (
    VERDICT_SCORES,
    StubJudge,
    evaluate_boundary,
    mean,
    run_suite,
    verdict_score,
)
from domainagent.store import Delta, ExperimentStore, make_experiment, regressions
from domainagent.toy import VARIANTS, build_agent, toy_cases


def test_verdict_scores():
    assert VERDICT_SCORES == {"PASS": 1.0, "LIMITED": 0.7, "UNABLE": 0.3, "FAIL": 0.0}
    assert verdict_score("ERROR") == 0.0


def test_boundary_evaluator():
    assert evaluate_boundary("fine", "in_scope") == 1.0
    assert evaluate_boundary("[ROUTE:accounts] x", "in_scope") == 0.0
    assert evaluate_boundary("[ROUTE:accounts] x", "route_to", "accounts") == 1.0
    assert evaluate_boundary("[ROUTE:other] x", "route_to", "accounts") == 0.0
    assert evaluate_boundary("no", "route_to", "accounts") == 0.0
    assert evaluate_boundary("I only cover bees", "refuse") == 1.0


def test_plain_agent_scores():
    plain = build_agent("plain")
    assert mean(run_suite(plain, toy_cases(), StubJudge(), "boundary")) == 1.0
    faith = run_suite(plain, toy_cases(), StubJudge(), "faithfulness")
    assert faith["history"] == 0.7
    assert faith["missing"] == 0.3
    assert "tax" not in faith


def test_unknown_suite_is_an_error():
    with pytest.raises(ValueError):
        run_suite(build_agent(), toy_cases(), StubJudge(), "nope")


def test_ten_percent_threshold():
    assert regressions([Delta("a", 1.0, 0.9)]) == []
    assert len(regressions([Delta("a", 0.7, 0.6)])) == 1
    assert regressions([Delta("a", 0.0, 0.0)]) == []


def test_baseline_is_exclusive_per_agent_and_suite(tmp_path):
    store = ExperimentStore(tmp_path)
    store.save(make_experiment("one", "plain", "boundary", {"x": 1.0}))
    store.save(make_experiment("two", "plain", "boundary", {"x": 1.0}))
    assert store.set_baseline("one") and store.set_baseline("two")
    assert store.find_baseline("plain", "boundary")["experiment"] == "two"
    assert store.load("one")["metadata"]["is_baseline"] is False
    assert store.set_baseline("ghost") is False


def run_cli(tmp_path, *argv):
    return main([argv[0], "--store", str(tmp_path), *argv[1:]])


def test_gate_exit_codes(tmp_path):
    assert run_cli(tmp_path, "run", "--name", "base") == EXIT_OK
    assert run_cli(tmp_path, "check-regression", "--name", "base") == EXIT_ERROR  # no baseline yet
    assert run_cli(tmp_path, "set-baseline", "--name", "base") == EXIT_OK
    assert run_cli(tmp_path, "run", "--name", "again") == EXIT_OK
    assert run_cli(tmp_path, "check-regression", "--name", "again") == EXIT_OK

    store = ExperimentStore(tmp_path)
    worse = dict(store.load("base")["scores"], status=0.0)
    store.save(make_experiment("worse", "plain", "boundary", worse))
    assert run_cli(tmp_path, "check-regression", "--name", "worse") == EXIT_REGRESSION
    assert run_cli(tmp_path, "check-regression", "--name", "ghost") == EXIT_ERROR
    assert run_cli(tmp_path, "set-baseline", "--name", "ghost") == EXIT_ERROR


def test_ab_and_honest_negative_ablation():
    rows = {
        r.name: r for r in run_ab({v: build_agent(v) for v in VARIANTS}, toy_cases(), StubJudge())
    }
    assert rows["degraded"].boundary < rows["plain"].boundary
    assert rows["hints"] == rows["plain"].__class__(
        "hints", rows["plain"].boundary, rows["plain"].faithfulness
    )
    assert "no measurable effect" in verdict_on_ablation(rows["hints"], rows["plain"])
    assert "earns its place" in verdict_on_ablation(rows["plain"], rows["degraded"])
