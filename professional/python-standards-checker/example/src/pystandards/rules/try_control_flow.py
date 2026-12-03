"""try-control-flow: do not use exceptions to ask "is this key / index / attribute there?"
(original rule 15).

Heuristic, on purpose. A ``try`` is flagged when all of these hold:

* a handler catches ``KeyError``, ``IndexError`` or ``AttributeError`` (alone or in a tuple),
* the ``try`` body is short (``try_max_body_statements``) and contains the matching
  operation (a subscript for the first two, an attribute access for the third),
* the handler does not ``raise``. Re-raising, or raising with added context, is the
  legitimate use of these exceptions and is left alone.
"""

import ast

from pystandards.rules.base import Finder, Origin, Rule

# exception name -> (node type that can raise it, suggested alternative)
_PROBES: dict[str, tuple[type[ast.expr], str]] = {
    "KeyError": (ast.Subscript, "test 'key in mapping' or use mapping.get()"),
    "IndexError": (ast.Subscript, "compare the index with len() first"),
    "AttributeError": (ast.Attribute, "use getattr() with a default or hasattr()"),
}


def _handler_names(handler: ast.ExceptHandler) -> list[str]:
    match handler.type:
        case ast.Name(id=name):
            return [name]
        case ast.Tuple(elts=elts):
            return [e.id for e in elts if isinstance(e, ast.Name)]
    return []


def _reraises(handler: ast.ExceptHandler) -> bool:
    return any(isinstance(n, ast.Raise) for stmt in handler.body for n in ast.walk(stmt))


def _body_has(body: list[ast.stmt], node_type: type[ast.expr]) -> bool:
    return any(isinstance(n, node_type) for stmt in body for n in ast.walk(stmt))


class TryFinder(Finder):
    def _check(self, node: ast.Try) -> None:
        limit = self.ctx.config.try_max_body_statements
        if len(node.body) <= limit:
            for handler in node.handlers:
                if _reraises(handler):
                    continue
                for name in _handler_names(handler):
                    probe = _PROBES.get(name)
                    if probe is not None and _body_has(node.body, probe[0]):
                        self.flag(
                            handler,
                            f"'except {name}' used as a lookup test; {probe[1]}",
                        )
                        break
        self.generic_visit(node)

    visit_Try = _check
    visit_TryStar = _check


class TryControlFlow(Rule):
    code = "try-control-flow"
    summary = "try/except KeyError, IndexError or AttributeError as a presence check"
    origin = Origin.ORIGINAL
    original_rule = 15
    finder = TryFinder
