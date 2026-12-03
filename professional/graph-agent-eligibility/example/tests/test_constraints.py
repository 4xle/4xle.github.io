import pytest
from grant_graph.constraints import Constraint, Verdict, combine, score


def rule(attribute: str, op: str, value: object) -> Constraint:
    return Constraint("rule:t", "activity:t", attribute, op, value, "test rule")


@pytest.mark.parametrize(
    ("op", "value", "actual", "expected"),
    [
        ("gte", 5, 12, Verdict.PASS),
        ("gte", 5, 4, Verdict.FAIL),
        ("lte", 50_000, 50_000, Verdict.PASS),
        ("lte", 50_000, 50_001, Verdict.FAIL),
        ("between", [1, 10], 10, Verdict.PASS),
        ("between", [1, 10], 0.5, Verdict.FAIL),
        ("in", ["north", "east"], "North", Verdict.PASS),  # case-insensitive
        ("in", ["north", "east"], "south", Verdict.FAIL),
        ("not_in", ["south"], "north", Verdict.PASS),
        ("not_in", ["south"], "south", Verdict.FAIL),
        ("eq", True, True, Verdict.PASS),
        ("eq", True, False, Verdict.FAIL),
        ("eq", 0.3, 0.1 + 0.2, Verdict.PASS),  # float equality uses a tolerance, not ==
    ],
)
def test_decidable_rules(
    op: str, value: object, actual: object, expected: Verdict
) -> None:
    finding = score(rule("x", op, value), {"x": actual})
    assert finding.verdict is expected
    assert not finding.missing


@pytest.mark.parametrize("profile", [{}, {"x": None}])
def test_missing_value_is_unknown_and_flagged(profile: dict) -> None:
    finding = score(rule("x", "gte", 5), profile)
    assert finding.verdict is Verdict.UNKNOWN
    assert finding.missing
    assert "no value supplied" in finding.reason


def test_unsupported_operator_is_unknown_not_pass() -> None:
    finding = score(rule("x", "approx", 5), {"x": 5})
    assert finding.verdict is Verdict.UNKNOWN
    assert not finding.missing  # supplying more data would not help
    assert "not supported" in finding.reason


@pytest.mark.parametrize(
    ("op", "value", "actual"),
    [
        ("gte", 5, "twelve"),  # string vs number
        ("gte", 5, True),  # bool must not be treated as 1
        ("eq", 1, True),
        ("eq", "yes", 1),
        ("in", "north", "north"),  # malformed rule: value should be a list
        ("between", [1], 3),  # malformed bounds
        ("in", ["a"], ["a"]),  # non-scalar actual
    ],
)
def test_incomparable_values_are_unknown(
    op: str, value: object, actual: object
) -> None:
    assert score(rule("x", op, value), {"x": actual}).verdict is Verdict.UNKNOWN


def test_combine_is_strong_kleene_and() -> None:
    assert combine([Verdict.PASS, Verdict.PASS]) is Verdict.PASS
    assert combine([Verdict.PASS, Verdict.UNKNOWN]) is Verdict.UNKNOWN
    assert combine([Verdict.UNKNOWN, Verdict.FAIL, Verdict.PASS]) is Verdict.FAIL
    assert combine([]) is Verdict.PASS
