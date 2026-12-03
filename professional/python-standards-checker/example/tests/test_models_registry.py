"""Data types, the rule contract and the registry."""

from pathlib import Path

import pytest

from pystandards.config import Config
from pystandards.models import FileReport, Report, Severity, Violation
from pystandards.registry import active_rules, all_rules, known_codes
from pystandards.rules.base import Finder, Origin, Rule


def violation(rule="r", line=1, severity=Severity.WARNING, path="a.py"):
    return Violation(Path(path), line, 0, rule, "msg", severity)


def test_severity_ordering():
    assert Severity.WARNING.rank < Severity.ERROR.rank


def test_violation_to_dict_is_json_friendly():
    data = violation(path="pkg/a.py").to_dict()
    assert data["path"] == "pkg/a.py"
    assert data["severity"] == "warning"


def test_violation_is_immutable():
    with pytest.raises(AttributeError):
        violation().line = 5  # type: ignore[misc]


def test_report_aggregation():
    report = Report(
        files=[
            FileReport(Path("a.py"), [violation("x"), violation("y"), violation("x")]),
            FileReport(Path("b.py"), error="boom"),
        ]
    )
    assert len(report.violations) == 3
    assert len(report.errors) == 1
    assert report.count_by_rule() == {"x": 2, "y": 1}
    summary = report.to_dict()["summary"]
    assert summary == {
        "files_checked": 2,
        "violations": 3,
        "errors": 1,
        "by_rule": {"x": 2, "y": 1},
    }


def test_empty_report():
    assert Report().to_dict()["summary"]["violations"] == 0


# ---------------------------------------------------------------- registry
def test_eleven_rules_ten_original_one_example():
    rules = all_rules()
    assert len(rules) == 11
    assert sum(r.origin is Origin.ORIGINAL for r in rules) == 10
    assert [r.code for r in rules if r.origin is Origin.EXAMPLE] == ["if-chain"]


def test_codes_unique_and_kebab_case():
    codes = [r.code for r in all_rules()]
    assert len(codes) == len(set(codes))
    assert all(code == code.lower() and " " not in code for code in codes)


def test_original_rule_numbers():
    numbers = sorted(r.original_rule for r in all_rules() if r.original_rule)
    assert numbers == [4, 5, 6, 8, 11, 12, 13, 14, 15, 16]


def test_known_codes_matches_registry():
    assert known_codes() == {r.code for r in all_rules()}


def test_all_rules_is_cached():
    assert all_rules() is all_rules()


def test_active_rules_default_is_everything():
    assert len(active_rules(Config())) == 11


def test_active_rules_select():
    assert [r.code for r in active_rules(Config(select=frozenset({"os-path"})))] == ["os-path"]


def test_active_rules_ignore():
    codes = {r.code for r in active_rules(Config(ignore=frozenset({"os-path"})))}
    assert "os-path" not in codes and len(codes) == 10


def test_every_rule_has_summary_and_finder():
    for rule in all_rules():
        assert rule.summary
        assert issubclass(rule.finder, Finder)


def test_rule_subclass_missing_metadata_is_rejected_at_definition():
    with pytest.raises(TypeError, match="must define"):

        class Incomplete(Rule):
            code = "x"


def test_complete_rule_subclass_is_accepted():
    class Complete(Rule):
        code = "demo"
        summary = "demo rule"
        origin = Origin.EXAMPLE
        finder = Finder

    assert Complete().check.__name__ == "check"
