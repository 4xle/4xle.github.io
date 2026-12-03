"""fn-length: a function should fit on one screen (original rule 4)."""

import ast

from pystandards.models import Severity
from pystandards.rules.base import Finder, Origin, Rule


def is_docstring(stmt: ast.stmt) -> bool:
    return (
        isinstance(stmt, ast.Expr)
        and isinstance(stmt.value, ast.Constant)
        and isinstance(stmt.value.value, str)
    )


def counted_lines(node: ast.FunctionDef | ast.AsyncFunctionDef) -> int:
    """Lines from ``def`` to the last statement, minus a leading docstring."""
    assert node.end_lineno is not None
    total = node.end_lineno - node.lineno + 1
    first = node.body[0]
    if is_docstring(first):
        assert first.end_lineno is not None
        total -= first.end_lineno - first.lineno + 1
    return total


class LengthFinder(Finder):
    def _check(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        limit = self.ctx.config.max_function_lines
        lines = counted_lines(node)
        if lines > limit:
            self.flag(
                node, f"function '{node.name}' is {lines} lines (limit {limit}, docstring excluded)"
            )
        self.generic_visit(node)

    visit_FunctionDef = _check
    visit_AsyncFunctionDef = _check


class FunctionLength(Rule):
    code = "fn-length"
    summary = "Functions longer than the configured number of lines"
    origin = Origin.ORIGINAL
    original_rule = 4
    severity = Severity.ERROR
    finder = LengthFinder
