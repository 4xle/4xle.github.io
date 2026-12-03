"""relative-import: absolute imports only (original rule 13)."""

import ast

from pystandards.rules.base import Finder, Origin, Rule


class RelativeFinder(Finder):
    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.level > 0:
            target = "." * node.level + (node.module or "")
            names = ", ".join(alias.name for alias in node.names)
            self.flag(
                node, f"relative import 'from {target} import {names}'; use the absolute path"
            )


class NoRelativeImports(Rule):
    code = "relative-import"
    summary = "from . import ... style imports"
    origin = Origin.ORIGINAL
    original_rule = 13
    finder = RelativeFinder
