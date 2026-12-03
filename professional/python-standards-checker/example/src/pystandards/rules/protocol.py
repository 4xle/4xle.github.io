"""protocol: prefer an abstract base class over ``typing.Protocol`` (original rule 16).

The original also flagged the import itself. This version flags the class definition
only, so importing ``Protocol`` to use it in a type check is not noise on its own.
Aliases (``from typing import Protocol as P``, ``import typing as t``) are tracked.
"""

import ast

from pystandards.rules.base import Context, Finder, Origin, Rule

_MODULES = {"typing", "typing_extensions"}


class ProtocolFinder(Finder):
    def __init__(self, rule: Rule, ctx: Context) -> None:
        super().__init__(rule, ctx)
        self.names: set[str] = set()  # local names bound to Protocol
        self.modules: set[str] = set()  # local names bound to typing / typing_extensions

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.level == 0 and node.module in _MODULES:
            for alias in node.names:
                if alias.name == "Protocol":
                    self.names.add(alias.asname or "Protocol")

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            if alias.name in _MODULES:
                self.modules.add(alias.asname or alias.name)

    def _is_protocol(self, base: ast.expr) -> bool:
        match base:
            case ast.Subscript(value=inner):
                return self._is_protocol(inner)
            case ast.Name(id=name):
                return name in self.names
            case ast.Attribute(value=ast.Name(id=mod), attr="Protocol"):
                return mod in self.modules
        return False

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        if any(self._is_protocol(base) for base in node.bases):
            self.flag(
                node,
                f"class '{node.name}' is a Protocol; prefer an abstract base class "
                "unless structural typing is genuinely required",
            )
        self.generic_visit(node)


class NoProtocol(Rule):
    code = "protocol"
    summary = "Protocol subclasses"
    origin = Origin.ORIGINAL
    original_rule = 16
    finder = ProtocolFinder
