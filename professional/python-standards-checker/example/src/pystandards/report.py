"""Output formats. Both are deterministic: files and violations are already sorted."""

import json

from pystandards.models import Report


def format_text(report: Report) -> str:
    lines: list[str] = []
    for file in report.files:
        if file.error is not None:
            lines.append(f"{file.path.as_posix()}: error: {file.error}")
        for v in file.violations:
            lines.append(
                f"{v.path.as_posix()}:{v.line}:{v.column + 1}: {v.rule} [{v.severity.value}] {v.message}"
            )
    total = len(report.violations)
    noun = "violation" if total == 1 else "violations"
    summary = f"{total} {noun} in {len(report.files)} file(s)"
    if report.errors:
        summary += f", {len(report.errors)} unreadable"
    lines.append(summary)
    return "\n".join(lines)


def format_json(report: Report) -> str:
    return json.dumps(report.to_dict(), indent=2, sort_keys=True)
