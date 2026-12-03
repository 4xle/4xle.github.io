"""An LLM client that replays recorded replies from files.

Layout: ``<root>/<purpose>/<key>.txt``. A missing recording raises, so a test never
silently falls back to a made-up answer. Every request is kept in ``calls``.
"""

from __future__ import annotations

from pathlib import Path

from citeheal.interfaces import LLMClient, LLMRequest


class RecordingMissing(LookupError):
    pass


class ReplayLLM(LLMClient):
    def __init__(self, root: Path) -> None:
        self.root = root
        self.calls: list[LLMRequest] = []

    def complete(self, request: LLMRequest) -> str:
        self.calls.append(request)
        path = self.root / request.purpose / f"{request.key}.txt"
        if not path.is_file():
            raise RecordingMissing(f"no recording at {path}")
        return path.read_text(encoding="utf-8")
