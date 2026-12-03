"""Persist accepted parser source, one file per source id."""

from __future__ import annotations

import re
from pathlib import Path

_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def valid_source_id(source_id: str) -> bool:
    return _ID.fullmatch(source_id) is not None


class ParserStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    def path_for(self, source_id: str) -> Path:
        if not valid_source_id(source_id):
            raise ValueError(f"invalid source id: {source_id!r}")
        return self.root / f"{source_id}.py"

    def save(self, source_id: str, code: str) -> Path:
        path = self.path_for(source_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(code, encoding="utf-8")
        return path

    def load(self, source_id: str) -> str | None:
        if not valid_source_id(source_id):
            return None
        path = self.path_for(source_id)
        if not path.is_file():
            return None
        return path.read_text(encoding="utf-8")
