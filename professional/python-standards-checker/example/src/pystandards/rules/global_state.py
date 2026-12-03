"""global-state: ``global`` and ``nonlocal`` statements (original rule 6)."""

import ast

from pystandards.rules.base import Finder, Origin, Rule


class GlobalFinder(Finder):
    def visit_Global(self, node: ast.Global) -> None:
        self.flag(node, f"'global {', '.join(node.names)}' rebinds module state from a function")

    def visit_Nonlocal(self, node: ast.Nonlocal) -> None:
        self.flag(
            node, f"'nonlocal {', '.join(node.names)}' rebinds a variable from an outer scope"
        )


class GlobalState(Rule):
    code = "global-state"
    summary = "global / nonlocal statements"
    origin = Origin.ORIGINAL
    original_rule = 6
    finder = GlobalFinder
