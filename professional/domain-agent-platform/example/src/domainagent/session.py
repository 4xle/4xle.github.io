"""Session capture: every message of a run is appended to a JSONL file."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class SessionRecorder:
    """Append-only JSONL log. With no path it records nothing."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path
        self._seq = 0

    def append(self, kind: str, turn: int, **fields: Any) -> None:
        if self._path is None:
            return
        record = {"seq": self._seq, "turn": turn, "kind": kind, **fields}
        self._seq += 1
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, sort_keys=True) + "\n")


def read_session(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]
