"""if-chain: long if/elif chains on one subject should be a ``match`` (EXAMPLE-ONLY rule).

This rule is not from the original project. It exists to show how a style preference
("use match/case for multi-way branching") becomes checkable: a chain qualifies only if
every branch compares the *same expression* with ``==`` or ``in`` against literals.
Anything fancier (ranges, calls, mixed subjects) is left alone because ``match`` would
not be an obvious improvement.
"""

import ast

from pystandards.models import Severity
from pystandards.rules.base import Context, Finder, Origin, Rule


def _literal(node: ast.expr) -> bool:
    match node:
        case ast.Constant():
            return True
        case ast.Tuple(elts=elts) | ast.List(elts=elts) | ast.Set(elts=elts):
            return all(_literal(e) for e in elts)
    return False


def _compare_subject(test: ast.Compare) -> str | None:
    if len(test.ops) != 1:
        return None
    right = test.comparators[0]
    match test.ops[0]:
        case ast.Eq():
            if _literal(right) and not _literal(test.left):
                return ast.dump(test.left)
            if _literal(test.left) and not _literal(right):
                return ast.dump(right)
        case ast.In():
            if _literal(right) and not _literal(test.left):
                return ast.dump(test.left)
    return None


def subject_of(test: ast.expr) -> str | None:
    """A canonical dump of the single expression ``test`` is comparing, or None."""
    match test:
        case ast.Compare():
            return _compare_subject(test)
        case ast.BoolOp(op=ast.Or(), values=values):
            subjects = {subject_of(v) for v in values}
            if len(subjects) == 1 and None not in subjects:
                return subjects.pop()
    return None


class ChainFinder(Finder):
    def __init__(self, rule: Rule, ctx: Context) -> None:
        super().__init__(rule, ctx)
        self.inner: set[int] = set()  # id() of every elif node, so tails are not re-flagged

    def visit_If(self, node: ast.If) -> None:
        if id(node) not in self.inner:
            self._examine(node)
        self.generic_visit(node)

    def _examine(self, head: ast.If) -> None:
        subject = subject_of(head.test)
        branches = 1
        current = head
        while len(current.orelse) == 1 and isinstance(current.orelse[0], ast.If):
            current = current.orelse[0]
            self.inner.add(id(current))
            if subject is not None and subject_of(current.test) == subject:
                branches += 1
            else:
                subject = None
        if subject is not None and branches >= self.ctx.config.if_chain_min_branches:
            self.flag(
                head,
                f"if/elif chain of {branches} branches on one subject; "
                "consider match/case (example-only rule)",
            )


class IfChain(Rule):
    code = "if-chain"
    summary = "if/elif chains comparing one value against literals (example-only)"
    origin = Origin.EXAMPLE
    severity = Severity.WARNING
    finder = ChainFinder
