"""Parser interface and the one built-in parser."""

from __future__ import annotations

import re
from abc import ABC, abstractmethod

from citeheal.contract import Entry


class BlockParser(ABC):
    name: str

    @abstractmethod
    def parse(self, block: str) -> list[Entry]:
        """Return one entry per recognised line. Unrecognised lines are simply skipped."""


class BracketParser(BlockParser):
    """Numbered brackets: ``[1] Title. https://host/path``."""

    name = "bracket"
    _LINE = re.compile(r"^\[(?P<key>\d+)\]\s+(?P<title>.+?)\.?\s+(?P<url>https?://\S+)$")

    def parse(self, block: str) -> list[Entry]:
        entries = []
        for raw in block.splitlines():
            line = raw.strip()
            found = self._LINE.match(line)
            if found is not None:
                entries.append(Entry(line, found["key"], found["title"], found["url"]))
        return entries
