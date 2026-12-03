"""reexport-all: no ``__all__`` at module level (original rule 14).

Only module-level code is inspected. A function or class body that happens to assign a
local called ``__all__`` is left alone, which is why the finder refuses to descend.
"""

import ast

from pystandards.rules.base import Finder, Origin, Rule

_MUTATORS = {"append", "extend", "insert"}
_ADVICE = "give each symbol one canonical import path"


def _is_all(target: ast.expr) -> bool:
    return isinstance(target, ast.Name) and target.id == "__all__"


class AllFinder(Finder):
    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        return None

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_ClassDef = visit_FunctionDef

    def visit_Assign(self, node: ast.Assign) -> None:
        if any(_is_all(t) for t in node.targets):
            self.flag(node, f"module defines '__all__'; {_ADVICE}")

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if _is_all(node.target):
            self.flag(node, f"module defines '__all__'; {_ADVICE}")

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        if _is_all(node.target):
            self.flag(node, f"module extends '__all__'; {_ADVICE}")

    def visit_Expr(self, node: ast.Expr) -> None:
        match node.value:
            case ast.Call(func=ast.Attribute(value=ast.Name(id="__all__"), attr=attr)):
                if attr in _MUTATORS:
                    self.flag(node, f"module calls '__all__.{attr}()'; {_ADVICE}")


class NoReexports(Rule):
    code = "reexport-all"
    summary = "Module-level __all__ definitions"
    origin = Origin.ORIGINAL
    original_rule = 14
    finder = AllFinder
