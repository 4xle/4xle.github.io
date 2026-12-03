"""Static screen for generated code: an AST walk that collects every finding.

This is a filter, not a proof. It removes the obvious ways to reach the file system,
the network or the interpreter's internals. It cannot see an infinite loop, a
pathological regex or a bug. The sandbox covers those, and the sandbox has limits of
its own (see ``sandbox.py``).
"""

from __future__ import annotations

import ast
from dataclasses import dataclass

ALLOWED_IMPORTS = frozenset({"re", "typing"})
FORBIDDEN_NAMES = frozenset(
    {
        "eval", "exec", "compile", "open", "input", "breakpoint", "help", "exit", "quit",
        "globals", "locals", "vars", "dir", "getattr", "setattr", "delattr", "hasattr",
        "type", "memoryview",
    }
)  # fmt: skip


@dataclass(frozen=True)
class Finding:
    rule: str
    line: int
    detail: str


class _Checker(ast.NodeVisitor):
    def __init__(self) -> None:
        self.findings: list[Finding] = []

    def _add(self, rule: str, node: ast.AST, detail: str) -> None:
        self.findings.append(Finding(rule, getattr(node, "lineno", 0), detail))

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            if alias.name.split(".")[0] not in ALLOWED_IMPORTS:
                self._add("import", node, f"import of {alias.name}")

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        root = (node.module or "").split(".")[0]
        if node.level > 0 or root not in ALLOWED_IMPORTS:
            self._add("import", node, f"import from {'.' * node.level}{node.module or ''}")

    def visit_Name(self, node: ast.Name) -> None:
        if node.id in FORBIDDEN_NAMES:
            self._add("forbidden-name", node, f"use of {node.id}")
        elif node.id.startswith("__"):
            self._add("dunder", node, f"use of {node.id}")

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr.startswith("__"):
            self._add("dunder", node, f"attribute .{node.attr}")
        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        # Blocks "{0.__class__}".format(x): attribute access hidden inside a string.
        if isinstance(node.value, str) and "__" in node.value:
            self._add("dunder-string", node, "string constant contains '__'")

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        if node.name.startswith("__"):
            self._add("dunder", node, f"definition of {node.name}")
        self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._add("async", node, "async functions are not part of the contract")


def _contract_findings(tree: ast.Module) -> list[Finding]:
    has_name = any(
        isinstance(stmt, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "NAME" for t in stmt.targets)
        and isinstance(stmt.value, ast.Constant)
        and isinstance(stmt.value.value, str)
        for stmt in tree.body
    )
    parse_defs = [s for s in tree.body if isinstance(s, ast.FunctionDef) and s.name == "parse"]
    found = []
    if not has_name:
        found.append(Finding("contract", 1, "missing module-level NAME = '<text>'"))
    if len(parse_defs) != 1 or len(parse_defs[0].args.args) != 1:
        found.append(Finding("contract", 1, "need exactly one def parse(block)"))
    return found


def check_source(code: str) -> list[Finding]:
    """Return every reason ``code`` is rejected. An empty list means it passed the screen."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return [Finding("syntax", exc.lineno or 0, exc.msg)]
    checker = _Checker()
    checker.visit(tree)
    return [*checker.findings, *_contract_findings(tree)]
