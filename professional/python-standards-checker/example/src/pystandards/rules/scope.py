"""Shared helper for walking one function's own statements."""

import ast
from collections.abc import Iterator

_NEW_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)


def own_nodes(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> Iterator[ast.AST]:
    """Yield every node in ``fn`` that is not inside a nested function, lambda or class.

    The nested scope node itself is yielded (so a nested ``def`` counts as a statement)
    but its children are not.
    """
    stack: list[ast.AST] = list(reversed(fn.body))
    while stack:
        node = stack.pop()
        yield node
        if isinstance(node, _NEW_SCOPES):
            continue
        stack.extend(reversed(list(ast.iter_child_nodes(node))))
