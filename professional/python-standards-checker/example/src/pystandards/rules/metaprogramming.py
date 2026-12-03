"""metaprogramming: dynamic-evaluation and attribute-poking builtins (original rule 8).

Calls are matched on the *bare builtin name*, so ``re.compile`` and ``obj.setattr`` are
not flagged. That trades one false positive for one false negative: a local function
called ``compile`` is flagged, and a method that wraps ``eval`` is not.
"""

import ast

from pystandards.models import Severity
from pystandards.rules.base import Finder, Origin, Rule

_DYNAMIC_CALLS = frozenset(
    {"eval", "exec", "compile", "__import__", "globals", "locals", "setattr", "delattr"}
)


class MetaFinder(Finder):
    def visit_Call(self, node: ast.Call) -> None:
        match node.func:
            case ast.Name(id=name) if name in _DYNAMIC_CALLS:
                self.flag(node, f"call to builtin '{name}()' evaluates or mutates code dynamically")
        self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr == "__dict__":
            self.flag(
                node,
                "direct '__dict__' access bypasses normal attribute handling",
                Severity.WARNING,
            )
        self.generic_visit(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        for keyword in node.keywords:
            match (keyword.arg, keyword.value):
                case ("metaclass", ast.Name(id="type")):
                    pass
                case ("metaclass", _):
                    self.flag(
                        node, f"class '{node.name}' uses a custom metaclass", Severity.WARNING
                    )
        self.generic_visit(node)


class Metaprogramming(Rule):
    code = "metaprogramming"
    summary = "eval / exec / setattr and similar dynamic features"
    origin = Origin.ORIGINAL
    original_rule = 8
    severity = Severity.ERROR
    finder = MetaFinder
