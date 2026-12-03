"""Layer three: redact secrets from a JSONL transcript at rest.

Each line is parsed and every *string inside* the JSON value is redacted,
then the line is re-serialised. Working on decoded strings rather than the
raw line matters twice over: a secret containing ``"`` or ``\\`` is stored
escaped in the raw text and would not match its literal value, and a regex
run over raw JSON can swallow an escape sequence and corrupt the line.
Lines that are not valid JSON fall back to raw-text redaction.
"""

import json
import os
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypeAlias

from secret_guard.scanner import Scanner

Json: TypeAlias = None | bool | int | float | str | list["Json"] | dict[str, "Json"]


@dataclass(slots=True)
class ScrubReport:
    lines_total: int = 0
    lines_changed: int = 0
    by_rule: Counter[str] = field(default_factory=Counter)


def _redact_json(value: Json, scanner: Scanner, report: ScrubReport) -> Json:
    if isinstance(value, str):
        redacted, findings = scanner.redact(value)
        report.by_rule.update(f.rule for f in findings)
        return redacted
    if isinstance(value, list):
        return [_redact_json(item, scanner, report) for item in value]
    if isinstance(value, dict):
        return {key: _redact_json(item, scanner, report) for key, item in value.items()}
    return value


def _redact_line(line: str, scanner: Scanner, report: ScrubReport) -> str:
    body = line.rstrip("\n")
    newline = line[len(body) :]
    try:
        parsed = json.loads(body)
    except json.JSONDecodeError:
        redacted, findings = scanner.redact(body)
        report.by_rule.update(f.rule for f in findings)
        return redacted + newline
    before = sum(report.by_rule.values())
    cleaned = _redact_json(parsed, scanner, report)
    match sum(report.by_rule.values()) - before:
        case 0:
            return line  # untouched lines keep their exact original bytes
        case _:
            return json.dumps(cleaned, ensure_ascii=False, separators=(",", ":")) + newline


def scrub_transcript(path: Path, scanner: Scanner) -> ScrubReport:
    """Redact ``path`` in place. The file is replaced atomically, or not at all."""
    report = ScrubReport()
    if not path.is_file():
        return report

    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    out: list[str] = []
    for line in lines:
        cleaned = _redact_line(line, scanner, report)
        report.lines_changed += cleaned != line
        out.append(cleaned)
    report.lines_total = len(lines)

    if report.lines_changed:
        mode = path.stat().st_mode
        fd, tmp_name = tempfile.mkstemp(
            dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
        )
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.writelines(out)
        os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    return report
