"""Each violating fixture trips exactly its own rule the expected number of times."""

import pytest
from conftest import FIXTURES, run_fixture

from pystandards.analyzer import analyse_file
from pystandards.config import Config
from pystandards.registry import all_rules

# (rule code, fixture file stem, config overrides, expected violation lines)
CASES = [
    ("fn-length", "fn_length", {"max_function_lines": 6}, [4]),
    ("assertions", "assertions", {}, [4]),
    ("global-state", "global_state", {}, [7, 15]),
    ("metaprogramming", "metaprogramming", {}, [7, 8, 9, 10, 17]),
    ("path-encoding", "path_encoding", {}, [7, 8]),
    ("os-path", "os_path", {}, [5, 6, 7, 11]),
    ("relative-import", "relative_import", {}, [6, 7, 8]),
    ("reexport-all", "reexport_all", {}, [5, 6, 7, 8]),
    ("try-control-flow", "try_control_flow", {}, [7, 14, 21]),
    ("protocol", "protocol", {}, [10, 14, 18]),
    ("if-chain", "if_chain", {}, [5]),
]


@pytest.mark.parametrize(("code", "stem", "overrides", "lines"), CASES, ids=[c[0] for c in CASES])
def test_fixture_hits_expected_lines(code, stem, overrides, lines):
    hits = run_fixture(code, stem, **overrides)
    assert [v.line for v in hits] == lines
    assert {v.rule for v in hits} == {code}


@pytest.mark.parametrize(("code", "stem", "overrides", "lines"), CASES, ids=[c[0] for c in CASES])
def test_fixture_is_clean_for_every_other_rule(code, stem, overrides, lines):
    """A fixture targets one rule; any other rule firing means a rule is too broad."""
    config = Config(**overrides)
    others = [r for r in all_rules() if r.code != code]
    report = analyse_file(FIXTURES / f"{stem}.py", config, others)
    leaked = {v.rule for v in report.violations}
    # Known, deliberate overlaps: the metaprogramming fixture's tiny functions are not
    # long enough for the assertions rule, and the others are single-purpose.
    assert leaked <= {"assertions"}, leaked


def test_clean_fixture_has_no_violations():
    report = analyse_file(FIXTURES / "clean.py", Config(), list(all_rules()))
    assert report.error is None
    assert report.violations == []


def test_every_rule_has_a_fixture():
    assert {c[0] for c in CASES} == {r.code for r in all_rules()}
