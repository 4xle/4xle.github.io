"""assertions: a minimum number of ``assert`` statements per function (original rule 5).

This is the bluntest rule in the set. It ships with exemptions and a statement-count
floor because a bare "at least N asserts" would flag every one-line helper.
"""

import ast

from pystandards.rules.base import Finder, Origin, Rule
from pystandards.rules.fn_length import is_docstring
from pystandards.rules.scope import own_nodes

_EXEMPT_DECORATORS = {"property", "cached_property", "abstractmethod", "overload"}


def _decorator_name(decorator: ast.expr) -> str | None:
    match decorator:
        case ast.Name(id=name):
            return name
        case ast.Attribute(attr=name):
            return name
        case ast.Call(func=func):
            return _decorator_name(func)
    return None


def _is_exempt(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    if fn.name.startswith("__") and fn.name.endswith("__"):
        return True
    return any(_decorator_name(d) in _EXEMPT_DECORATORS for d in fn.decorator_list)


class AssertionFinder(Finder):
    def _check(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        if not _is_exempt(node):
            nodes = list(own_nodes(node))
            asserts = sum(isinstance(n, ast.Assert) for n in nodes)
            statements = sum(
                isinstance(n, ast.stmt) and not is_docstring(n) and not isinstance(n, ast.Pass)
                for n in nodes
            )
            config = self.ctx.config
            if statements >= config.assertion_min_statements and asserts < config.min_assertions:
                self.flag(
                    node,
                    f"function '{node.name}' has {asserts} assertion(s), "
                    f"minimum {config.min_assertions} ({statements} statements)",
                )
        self.generic_visit(node)

    visit_FunctionDef = _check
    visit_AsyncFunctionDef = _check


class AssertionDensity(Rule):
    code = "assertions"
    summary = "Non-trivial functions with fewer assertions than the minimum"
    origin = Origin.ORIGINAL
    original_rule = 5
    finder = AssertionFinder
