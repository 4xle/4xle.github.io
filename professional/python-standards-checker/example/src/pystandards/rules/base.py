"""The rule contract: a registry-friendly base class and a visitor that records findings."""

import ast
from abc import ABC
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import ClassVar

from pystandards.config import Config
from pystandards.models import Severity, Violation


class Origin(str, Enum):
    """Whether a rule mirrors one in the original project or was added for this example."""

    ORIGINAL = "original"
    EXAMPLE = "example-only"


@dataclass(frozen=True, slots=True)
class Context:
    """What a rule may look at besides the tree."""

    path: Path
    source: str
    config: Config


class Finder(ast.NodeVisitor):
    """An ``ast.NodeVisitor`` that collects violations for one rule on one file."""

    def __init__(self, rule: "Rule", ctx: Context) -> None:
        self.rule = rule
        self.ctx = ctx
        self.hits: list[Violation] = []

    def flag(self, node: ast.AST, message: str, severity: Severity | None = None) -> None:
        self.hits.append(
            Violation(
                path=self.ctx.path,
                line=getattr(node, "lineno", 1),
                column=getattr(node, "col_offset", 0),
                rule=self.rule.code,
                message=message,
                severity=severity or self.rule.severity,
            )
        )


class Rule(ABC):
    """A named check. Subclasses declare metadata and the :class:`Finder` that does the work.

    Rules hold no per-file state; everything file-specific lives on the finder, so one
    rule instance can be reused across files.
    """

    code: ClassVar[str]
    summary: ClassVar[str]
    origin: ClassVar[Origin]
    original_rule: ClassVar[int | None] = None
    severity: ClassVar[Severity] = Severity.WARNING
    finder: ClassVar[type[Finder]]

    def __init_subclass__(cls, **kwargs: object) -> None:
        super().__init_subclass__(**kwargs)
        missing = [
            name for name in ("code", "summary", "origin", "finder") if not hasattr(cls, name)
        ]
        if missing:
            raise TypeError(f"{cls.__name__} must define: {', '.join(missing)}")

    def check(self, tree: ast.AST, ctx: Context) -> list[Violation]:
        finder = self.finder(self, ctx)
        finder.visit(tree)
        return finder.hits
