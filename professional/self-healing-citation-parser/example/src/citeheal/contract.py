"""The host-side contract for parsers: entry shape, validation and coverage.

Generated code only returns plain data. The host decides whether that data is
believable and computes coverage itself. A candidate never reports its own score.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

FIELDS = ("line", "key", "title", "url")
_FENCE = re.compile(r"```(?:python|json)?[ \t]*\n(.*?)```", re.DOTALL)


@dataclass(frozen=True)
class Entry:
    line: str
    key: str
    title: str
    url: str


@dataclass(frozen=True)
class ParseResult:
    parser: str
    entries: tuple[Entry, ...]
    coverage: float


def content_lines(block: str) -> list[str]:
    return [line.strip() for line in block.splitlines() if line.strip()]


def coverage(block: str, entries: list[Entry]) -> float:
    """Share of the block's non-blank lines that some entry claims, counted by the host."""
    lines = content_lines(block)
    if not lines:
        return 0.0
    return len({entry.line for entry in entries}) / len(lines)


def validate_entries(block: str, raw: object) -> tuple[list[Entry], str | None]:
    """Turn untrusted parser output into entries, or return the reason it is rejected."""
    if not isinstance(raw, list):
        return [], "parse() did not return a list"
    lines = set(content_lines(block))
    entries: list[Entry] = []
    for item in raw:
        entry, error = _validate_one(item, lines)
        if entry is None:
            return [], error
        entries.append(entry)
    return entries, None


def _validate_one(item: object, lines: set[str]) -> tuple[Entry | None, str | None]:
    if not isinstance(item, dict):
        return None, "entry is not an object"
    bad = [name for name in FIELDS if not isinstance(item.get(name), str)]
    if bad:
        return None, f"entry fields missing or not text: {bad}"
    entry = Entry(**{name: item[name] for name in FIELDS})
    if entry.line not in lines:
        return None, "entry line is not a line of the block"
    if not entry.key or not entry.title:
        return None, "empty key or title"
    for name in ("key", "title", "url"):
        value = getattr(entry, name)
        if value and value not in entry.line:
            return None, f"{name} is not a substring of its own line"
    return entry, None


def extract_fence(text: str) -> str | None:
    """Return the first fenced block, or the bare text if there is no fence at all."""
    match _FENCE.search(text):
        case None if "```" in text:
            return None
        case None:
            return text.strip() or None
        case found:
            return found.group(1)


def parse_json(text: str) -> tuple[object | None, str | None]:
    """The one place a try/except is used: decoding text from outside the process."""
    try:
        return json.loads(text), None
    except json.JSONDecodeError as exc:
        return None, f"invalid JSON: {exc.msg}"
