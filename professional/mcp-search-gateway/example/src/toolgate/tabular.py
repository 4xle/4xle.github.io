"""Header-once tabular encoding for JSON-shaped tool output.

JSON repeats every key on every row. When a value is a list of objects that
share the same keys, this encoder writes the keys once and then one line per
row::

    [3]{id,title,tags}:
    note-001,Groceries,["home"]
    note-002,Standup agenda,[]
    note-003,"Ideas, unsorted",["work","later"]

Rules, chosen so that ``decode(encode(x)) == x`` for any JSON value:

* A cell is written bare only when it is a string that cannot be mistaken for
  anything else (no delimiter, quote, backslash, newline or surrounding space;
  does not look like a number, ``true``/``false``/``null`` or JSON).
  Everything else is written as compact JSON.
* A top-level object becomes ``key: cell`` lines; a member that is itself
  tabular becomes an indented table block.
* Anything that is neither falls back to compact JSON, which is still valid
  input for ``decode``.
"""

from __future__ import annotations

import json
import re
from typing import Any

_NUMBER = re.compile(r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?")
_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*")
_TABLE_HEADER = re.compile(
    r"(?P<key>[A-Za-z_][A-Za-z0-9_.-]*)?\[(?P<n>\d+)\]\{(?P<cols>[^{}]*)\}:"
)
_DICT_LINE = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*: ")
_LITERALS = frozenset({"true", "false", "null"})
_UNSAFE = frozenset(',"\\\n\r\t')
_INDENT = "  "
_DECODER = json.JSONDecoder()


class TabularDecodeError(ValueError):
    """The text is not valid tabular output (or JSON)."""


def _is_bare(value: Any) -> bool:
    return (
        isinstance(value, str)
        and value != ""
        and value == value.strip()
        and not _UNSAFE.intersection(value)
        and value[0] not in "[{"
        and value not in _LITERALS
        and not _NUMBER.fullmatch(value)
    )


def _cell(value: Any) -> str:
    return (
        value
        if _is_bare(value)
        else json.dumps(value, separators=(",", ":"), ensure_ascii=False)
    )


def _is_table(value: Any) -> bool:
    if not isinstance(value, list) or len(value) < 2:
        return False
    if not all(isinstance(row, dict) and row for row in value):
        return False
    keys = list(value[0])
    return all(_KEY.fullmatch(k) for k in keys) and all(
        list(row) == keys for row in value
    )


def _table_lines(
    rows: list[dict[str, Any]], key: str = "", indent: str = ""
) -> list[str]:
    columns = list(rows[0])
    header = f"{key}[{len(rows)}]{{{','.join(columns)}}}:"
    return [
        header,
        *(indent + ",".join(_cell(row[c]) for c in columns) for row in rows),
    ]


def encode(data: Any) -> str:
    if _is_table(data):
        return "\n".join(_table_lines(data))
    if isinstance(data, dict) and data and all(_KEY.fullmatch(k) for k in data):
        lines: list[str] = []
        for key, value in data.items():
            if _is_table(value):
                lines.extend(_table_lines(value, key, _INDENT))
            else:
                lines.append(f"{key}: {_cell(value)}")
        return "\n".join(lines)
    return json.dumps(data, separators=(",", ":"), ensure_ascii=False)


# --- decoding ----------------------------------------------------------------


def _parse_bare(text: str) -> Any:
    if text in _LITERALS or _NUMBER.fullmatch(text):
        return json.loads(text)
    if text == "":
        raise TabularDecodeError("empty cell")
    return text


def split_row(row: str) -> list[Any]:
    """Split one row into decoded cells, honouring JSON strings, lists and objects."""
    cells: list[Any] = []
    i = 0
    while True:
        if i < len(row) and row[i] in '"[{':
            try:
                value, i = _DECODER.raw_decode(row, i)
            except json.JSONDecodeError as exc:
                raise TabularDecodeError(
                    f"bad JSON cell at column {i}: {exc.msg}"
                ) from exc
            cells.append(value)
        else:
            end = row.find(",", i)
            end = len(row) if end == -1 else end
            cells.append(_parse_bare(row[i:end]))
            i = end
        if i == len(row):
            return cells
        if row[i] != ",":
            raise TabularDecodeError(f"expected ',' at column {i}")
        i += 1


def _read_table(header: re.Match[str], body: list[str]) -> list[dict[str, Any]]:
    columns = header["cols"].split(",")
    expected = int(header["n"])
    if len(body) != expected:
        raise TabularDecodeError(f"header promises {expected} rows, found {len(body)}")
    rows = []
    for line in body:
        cells = split_row(line)
        if len(cells) != len(columns):
            raise TabularDecodeError(
                f"row has {len(cells)} cells, header has {len(columns)}"
            )
        rows.append(dict(zip(columns, cells, strict=True)))
    return rows


def decode(text: str) -> Any:
    lines = text.split("\n")
    first = _TABLE_HEADER.fullmatch(lines[0])
    if first and first["key"] is None:
        return _read_table(first, lines[1:])
    if not (first or _DICT_LINE.match(lines[0])):
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise TabularDecodeError(f"not tabular and not JSON: {exc.msg}") from exc

    result: dict[str, Any] = {}
    i = 0
    while i < len(lines):
        line = lines[i]
        header = _TABLE_HEADER.fullmatch(line)
        if header:
            body_end = i + 1
            while body_end < len(lines) and lines[body_end].startswith(_INDENT):
                body_end += 1
            body = [b[len(_INDENT) :] for b in lines[i + 1 : body_end]]
            result[header["key"]] = _read_table(header, body)
            i = body_end
            continue
        key, sep, rest = line.partition(": ")
        if not sep or not _KEY.fullmatch(key):
            raise TabularDecodeError(
                f"line {i + 1} is neither 'key: value' nor a table header"
            )
        cells = split_row(rest)
        if len(cells) != 1:
            raise TabularDecodeError(f"line {i + 1} holds more than one value")
        result[key] = cells[0]
        i += 1
    return result
