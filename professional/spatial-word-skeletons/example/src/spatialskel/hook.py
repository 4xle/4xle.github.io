"""Harness interception: redirect large geo-file reads to a cached skeleton.

The payload and reply follow the agent harness's pre-tool-use hook shape (see the agent
secret guard project for that contract): JSON in, and either nothing (pass through) or a
reply that allows the call with ``updatedInput``. Every path returns without raising, because
a failing hook can block the agent's tool call.

Rules:

* ``Read`` of a geo file over the size threshold: swap ``file_path`` for a skeleton file;
* ``Bash`` that is a single ``cat``/``head``/``tail``/``less``/``more``/``jq`` of one large
  geo file: rewrite to ``spatialskel skeleton <file>``;
* any compound command (``&&``, ``;``, ``|``), redirect, here-doc or substitution: untouched;
* small files, non-geo files, missing files: untouched.
"""

from __future__ import annotations

import shlex
from pathlib import Path
from typing import Any, Protocol

from spatialskel.geometry import parse_geojson_collection
from spatialskel.skeleton import render_document

DEFAULT_MAX_BYTES = 32_768
GEO_SUFFIXES = (".geojson",)
DUMP_COMMANDS = ("cat", "head", "tail", "less", "more")
_OPERATOR_CHARS = frozenset(";<>|&()")


class FileSizes(Protocol):
    def size(self, path: Path) -> int | None: ...


class Renderer(Protocol):
    def skeleton_path(self, path: Path) -> Path | None: ...


class DiskSizes:
    def size(self, path: Path) -> int | None:
        if not path.is_file():
            return None
        return path.stat().st_size


class CachedRenderer:
    """Render a skeleton file into a cache directory, named by the source's tag."""

    def __init__(self, cache_dir: Path) -> None:
        self.cache_dir = cache_dir

    def skeleton_path(self, path: Path) -> Path | None:
        if not path.is_file():
            return None
        doc = parse_geojson_collection(path.read_text(encoding="utf-8"))
        if doc is None:
            return None
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        target = self.cache_dir / f"{path.stem}.{doc.tag}.skl"
        target.write_text(render_document(doc, path.name), encoding="utf-8")
        return target


def is_geo_path(text: str) -> bool:
    return text.lower().endswith(GEO_SUFFIXES)


def _tokens(lexer: shlex.shlex) -> list[str] | None:
    try:
        return list(lexer)
    except ValueError:  # unbalanced quotes: not ours to interpret
        return None


def _split_command(command: str) -> list[str] | None:
    """Tokenise like a shell; None when it is not a plain, single command."""
    if "$(" in command or "`" in command:
        return None
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = False
    tokens = _tokens(lexer)
    if tokens is None:
        return None
    if any(all(ch in _OPERATOR_CHARS for ch in token) for token in tokens):
        return None
    return tokens


def _other_args_ok(program: str, others: list[str]) -> bool:
    """For jq anything goes (filter, flags); for dump tools only flags and counts."""
    if program == "jq":
        return True
    return all(a.startswith("-") or a.isdigit() for a in others)


def rewrite_command(command: str, sizes: FileSizes, max_bytes: int) -> str | None:
    tokens = _split_command(command)
    if not tokens:
        return None
    program, args = tokens[0], tokens[1:]
    if program != "jq" and program not in DUMP_COMMANDS:
        return None
    geo = [a for a in args if is_geo_path(a)]
    if len(geo) != 1:
        return None
    others = [a for a in args if not is_geo_path(a)]
    if not _other_args_ok(program, others):
        return None
    size = sizes.size(Path(geo[0]))
    if size is None or size <= max_bytes:
        return None
    return f"spatialskel skeleton {shlex.quote(geo[0])}"


def _allow(updated: dict[str, Any], reason: str) -> dict[str, Any]:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "permissionDecisionReason": reason,
            "updatedInput": updated,
        }
    }


def _rewrite_read(
    tool_input: dict[str, Any], sizes: FileSizes, renderer: Renderer, limit: int
) -> dict[str, Any] | None:
    raw = tool_input.get("file_path")
    if not (isinstance(raw, str) and is_geo_path(raw)):
        return None
    size = sizes.size(Path(raw))
    if size is None or size <= limit:
        return None
    target = renderer.skeleton_path(Path(raw))
    if target is None:
        return None
    updated = {k: v for k, v in tool_input.items() if k not in ("offset", "limit")}
    updated["file_path"] = str(target)
    return _allow(updated, "raw geo file exceeds the size threshold; showing its skeleton")


def _rewrite_bash(
    tool_input: dict[str, Any], sizes: FileSizes, limit: int
) -> dict[str, Any] | None:
    command = tool_input.get("command")
    if not isinstance(command, str):
        return None
    new = rewrite_command(command, sizes, limit)
    if new is None:
        return None
    return _allow({**tool_input, "command": new}, "geo-file dump rewritten to its skeleton")


def process(
    payload: object,
    sizes: FileSizes,
    renderer: Renderer,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> dict[str, Any] | None:
    """Return the hook reply, or None to let the call through untouched."""
    if not isinstance(payload, dict):
        return None
    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        return None
    match payload.get("tool_name"):
        case "Read":
            return _rewrite_read(tool_input, sizes, renderer, max_bytes)
        case "Bash":
            return _rewrite_bash(tool_input, sizes, max_bytes)
        case _:
            return None
