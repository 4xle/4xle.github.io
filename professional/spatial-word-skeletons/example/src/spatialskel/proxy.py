"""Query-output proxy: replace a value only if it is a large geometry payload.

The proxy sees only the text a command printed. It never looks at the SQL or the command
line, so an alias, a view or a function cannot make a scalar look like a geometry or the
reverse. A value is replaced when both hold:

1. it parses at runtime as a geometry (a GeoJSON geometry or Feature, or WKT/EWKT);
2. it is longer than the size threshold.

Everything else, including a short polygon, an area, a count or prose, is passed through
byte for byte. Anything the example cannot represent (out of domain, holes, multi-part) is
also passed through: failing closed means the agent sees too much, never a wrong summary.
"""

from __future__ import annotations

import re
from typing import Protocol

from spatialskel.geometry import Feature, feature_from_json_text, feature_from_wkt
from spatialskel.skeleton import build_skeleton, render_row

MIN_REPLACE_BYTES = 256
_SEPARATORS = re.compile(r"(\t|\|)")
_WKT_WORDS = ("POINT", "LINESTRING", "POLYGON", "SRID=")


def parse_payload(value: str) -> Feature | None:
    """Runtime-parse one candidate value as a geometry; None means 'not a geometry'."""
    text = value.strip()
    if not text:
        return None
    if text.startswith("{"):
        return feature_from_json_text("G", text)
    if text.upper().startswith(_WKT_WORDS):
        return feature_from_wkt("G", text)
    return None


def summarise(value: str, threshold: int = MIN_REPLACE_BYTES) -> str | None:
    """The replacement text for a value, or None to keep it as it is."""
    if len(value.strip().encode("utf-8")) <= threshold:
        return None
    feature = parse_payload(value)
    if feature is None:
        return None
    return f"<geometry {render_row(build_skeleton(feature))}>"


def _filter_piece(piece: str, threshold: int) -> tuple[str, bool]:
    summary = summarise(piece, threshold)
    if summary is None:
        return piece, False
    lead = piece[: len(piece) - len(piece.lstrip())]
    trail = piece[len(piece.rstrip()) :]
    return f"{lead}{summary}{trail}", True


def filter_line(line: str, threshold: int = MIN_REPLACE_BYTES) -> tuple[str, int]:
    body = line.rstrip("\r\n")
    ending = line[len(body) :]
    whole, hit = _filter_piece(body, threshold)
    if hit:
        return whole + ending, 1
    pieces = _SEPARATORS.split(body)
    replaced = 0
    for index in range(0, len(pieces), 2):  # odd entries are the separators themselves
        pieces[index], hit = _filter_piece(pieces[index], threshold)
        replaced += int(hit)
    return "".join(pieces) + ending, replaced


def filter_text(text: str, threshold: int = MIN_REPLACE_BYTES) -> tuple[str, int]:
    """Filter command output; returns the new text and how many values were replaced."""
    out: list[str] = []
    total = 0
    for line in text.splitlines(keepends=True):
        new, count = filter_line(line, threshold)
        out.append(new)
        total += count
    return "".join(out), total


class CommandRunner(Protocol):
    def run(self, argv: list[str]) -> tuple[int, str]:
        """Run a command; return (exit code, stdout text)."""
        ...


def run_proxied(
    argv: list[str], runner: CommandRunner, threshold: int = MIN_REPLACE_BYTES
) -> tuple[int, str]:
    """Run the command untouched, then filter only its stdout."""
    code, stdout = runner.run(argv)
    filtered, _ = filter_text(stdout, threshold)
    return code, filtered
