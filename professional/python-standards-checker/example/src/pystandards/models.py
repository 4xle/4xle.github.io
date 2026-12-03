"""Plain data types shared by the rules, the analyser and the reporters."""

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any


class Severity(str, Enum):
    """How serious a finding is. Ordered: a warning is below an error."""

    WARNING = "warning"
    ERROR = "error"

    @property
    def rank(self) -> int:
        match self:
            case Severity.WARNING:
                return 1
            case Severity.ERROR:
                return 2
        raise AssertionError(f"unhandled severity: {self!r}")


@dataclass(frozen=True, slots=True)
class Violation:
    """One finding: where it is, which rule produced it and what to do about it."""

    path: Path
    line: int
    column: int
    rule: str
    message: str
    severity: Severity

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path.as_posix(),
            "line": self.line,
            "column": self.column,
            "rule": self.rule,
            "message": self.message,
            "severity": self.severity.value,
        }


@dataclass(slots=True)
class FileReport:
    """Everything learned about one file. ``error`` is set when it could not be parsed."""

    path: Path
    violations: list[Violation] = field(default_factory=list)
    error: str | None = None


@dataclass(slots=True)
class Report:
    """All file reports for one run, plus the helpers the CLI needs."""

    files: list[FileReport] = field(default_factory=list)

    @property
    def violations(self) -> list[Violation]:
        return [v for f in self.files for v in f.violations]

    @property
    def errors(self) -> list[FileReport]:
        return [f for f in self.files if f.error is not None]

    def count_by_rule(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for violation in self.violations:
            counts[violation.rule] = counts.get(violation.rule, 0) + 1
        return dict(sorted(counts.items()))

    def to_dict(self) -> dict[str, Any]:
        return {
            "files": [
                {
                    "path": f.path.as_posix(),
                    "error": f.error,
                    "violations": [v.to_dict() for v in f.violations],
                }
                for f in self.files
            ],
            "summary": {
                "files_checked": len(self.files),
                "violations": len(self.violations),
                "errors": len(self.errors),
                "by_rule": self.count_by_rule(),
            },
        }
