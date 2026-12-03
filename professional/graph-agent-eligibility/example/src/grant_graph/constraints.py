"""Tri-state constraint scoring.

Every rule evaluates to PASS, FAIL or UNKNOWN. UNKNOWN is a first-class answer:
missing data, an operator we do not support, or values we cannot meaningfully
compare all produce UNKNOWN with a reason, never a silent pass or fail.

Combining verdicts uses Kleene's strong three-valued AND:
any FAIL -> FAIL, else any UNKNOWN -> UNKNOWN, else PASS.
"""

from __future__ import annotations

import math
import operator
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class Verdict(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    UNKNOWN = "unknown"


class Op(StrEnum):
    GTE = "gte"
    LTE = "lte"
    EQ = "eq"
    IN = "in"
    NOT_IN = "not_in"
    BETWEEN = "between"


_SYMBOL = {
    Op.GTE: ">=",
    Op.LTE: "<=",
    Op.EQ: "==",
    Op.IN: "in",
    Op.NOT_IN: "not in",
    Op.BETWEEN: "between",
}
_ORDER = {Op.GTE: operator.ge, Op.LTE: operator.le}


@dataclass(frozen=True)
class Constraint:
    rule_id: str
    source: str  # the listing, practice or funding programme that imposes the rule
    attribute: str
    op: str  # kept as a raw string: data may contain operators this code does not know
    value: Any
    text: str


@dataclass(frozen=True)
class Finding:
    constraint: Constraint
    verdict: Verdict
    actual: Any
    reason: str
    missing: (
        bool  # True when UNKNOWN because the applicant has not supplied the attribute
    )


def _is_number(x: object) -> bool:
    # bool is a subclass of int; "True >= 5" must not be a numeric comparison.
    return isinstance(x, int | float) and not isinstance(x, bool)


def _is_scalar(x: object) -> bool:
    return isinstance(x, str | int | float | bool)


def _same(a: object, b: object) -> bool:
    match (a, b):
        case (bool(), bool()):
            return a == b
        case (bool(), _) | (_, bool()):
            return False
        case (int() | float(), int() | float()):
            return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)
        case (str(), str()):
            return a.casefold() == b.casefold()
        case _:
            return False


def _op_of(raw: object) -> Op | None:
    try:
        return Op(raw)
    except (ValueError, TypeError):
        return None


def _unknown(
    c: Constraint, actual: object, reason: str, *, missing: bool = False
) -> Finding:
    return Finding(c, Verdict.UNKNOWN, actual, reason, missing)


def _decided(c: Constraint, op: Op, actual: object, ok: bool) -> Finding:
    reason = f"{c.attribute} = {actual!r}; required {_SYMBOL[op]} {c.value!r}"
    return Finding(c, Verdict.PASS if ok else Verdict.FAIL, actual, reason, False)


def score(c: Constraint, profile: Mapping[str, Any]) -> Finding:
    """Evaluate one constraint against an applicant profile."""
    match (_op_of(c.op), profile.get(c.attribute)):
        case (None, _):
            return _unknown(
                c,
                None,
                f"operator {c.op!r} is not supported, so the rule was not evaluated",
            )
        case (_, None):
            return _unknown(
                c, None, f"no value supplied for {c.attribute!r}", missing=True
            )
        case (Op.GTE | Op.LTE as op, actual):
            return _order(c, op, actual)
        case (Op.BETWEEN, actual):
            return _between(c, actual)
        case (Op.EQ, actual):
            return _equal(c, actual)
        case (op, actual):  # IN / NOT_IN
            return _member(c, op, actual)


def _order(c: Constraint, op: Op, actual: Any) -> Finding:
    match (actual, c.value):
        case (a, b) if _is_number(a) and _is_number(b):
            return _decided(c, op, a, _ORDER[op](a, b))
        case _:
            return _unknown(
                c,
                actual,
                f"cannot order {type(actual).__name__} against {type(c.value).__name__}",
            )


def _between(c: Constraint, actual: Any) -> Finding:
    match (c.value, actual):
        case ([low, high], a) if all(_is_number(x) for x in (low, high, a)):
            return _decided(c, Op.BETWEEN, a, low <= a <= high)
        case ([low, high], _) if _is_number(low) and _is_number(high):
            return _unknown(
                c, actual, f"cannot place {type(actual).__name__} in a numeric range"
            )
        case _:
            return _unknown(
                c, actual, f"rule bounds {c.value!r} are not a [low, high] pair"
            )


def _equal(c: Constraint, actual: Any) -> Finding:
    match (actual, c.value):
        case (bool(), bool()):
            return _decided(c, Op.EQ, actual, _same(actual, c.value))
        case (bool(), int() | float() | str()) | (int() | float() | str(), bool()):
            reason = f"cannot compare {type(actual).__name__} with {type(c.value).__name__}"
            return _unknown(c, actual, reason)
        case (int() | float(), int() | float()) | (str(), str()):
            return _decided(c, Op.EQ, actual, _same(actual, c.value))
        case (int() | float() | str(), int() | float() | str()):
            reason = f"cannot compare {type(actual).__name__} with {type(c.value).__name__}"
            return _unknown(c, actual, reason)
        case _:
            return _unknown(c, actual, "equality is only defined for scalar values")


def _member(c: Constraint, op: Op, actual: Any) -> Finding:
    match c.value:
        case list() as options if _is_scalar(actual):
            member = any(_same(actual, item) for item in options)
            return _decided(c, op, actual, member if op is Op.IN else not member)
        case list():
            return _unknown(c, actual, "membership is only defined for scalar values")
        case _:
            return _unknown(c, actual, f"rule value {c.value!r} is not a list")


def combine(verdicts: Iterable[Verdict]) -> Verdict:
    """Strong Kleene AND. An empty set of rules is vacuously PASS."""
    seen = set(verdicts)
    match (Verdict.FAIL in seen, Verdict.UNKNOWN in seen):
        case (True, _):
            return Verdict.FAIL
        case (_, True):
            return Verdict.UNKNOWN
        case _:
            return Verdict.PASS
