"""os-path: use ``pathlib`` instead of ``os.path`` (original rule 12).

The original flagged import statements only. This version also flags ``os.path.<x>``
attribute use when the ``os`` name is imported, which is where most uses actually are.
"""

import ast

from pystandards.rules.base import Context, Finder, Origin, Rule

_HINT = "use pathlib.Path"


class OsPathFinder(Finder):
    def __init__(self, rule: Rule, ctx: Context) -> None:
        super().__init__(rule, ctx)
        self.os_names: set[str] = set()

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            match alias.name:
                case "os.path":
                    self.flag(node, f"'import os.path': {_HINT}")
                    self.os_names.add("os")
                case "os":
                    self.os_names.add(alias.asname or "os")

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.level:
            return
        match node.module:
            case "os.path":
                self.flag(node, f"'from os.path import ...': {_HINT}")
            case "os":
                if any(alias.name == "path" for alias in node.names):
                    self.flag(node, f"'from os import path': {_HINT}")

    def visit_Attribute(self, node: ast.Attribute) -> None:
        match node:
            case ast.Attribute(value=ast.Name(id=name), attr="path") if name in self.os_names:
                self.flag(node, f"'{name}.path' used: {_HINT}")
        self.generic_visit(node)


class NoOsPath(Rule):
    code = "os-path"
    summary = "os.path imports and attribute use"
    origin = Origin.ORIGINAL
    original_rule = 12
    finder = OsPathFinder
