"""Extractor interface and a deterministic, rule-based stand-in for an LLM."""

import re
from abc import ABC, abstractmethod

from docgraph.embed import Model
from docgraph.models import RawFact
from docgraph.text import collapse_ws

_ENTITY = r"[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?"
_CLAIM = re.compile(
    rf"(?P<s>{_ENTITY})\s+(?P<p>(?i:supplies|owns|audits|licenses|partners\s+with|sponsors))\s+"
    rf"(?P<o>{_ENTITY})"
)
_CONTACT = re.compile(rf"(?P<s>{_ENTITY})\s+(?P<p>contact): (?P<o>\S+?)\.(?:\s|$)")


class Extractor(Model):
    name = "extractor"

    @abstractmethod
    def extract(self, text: str) -> list[RawFact]:
        """Return the claims found in one section, each with its supporting quote."""


class StubExtractor(Extractor):
    """Same input, same output, no network. Counts calls so tests can assert on them."""

    def __init__(self) -> None:
        self.calls = 0

    def extract(self, text: str) -> list[RawFact]:
        self.calls += 1
        found: list[RawFact] = []
        for pattern in (_CLAIM, _CONTACT):
            for m in pattern.finditer(text):
                parts = (m["s"], m["p"], m["o"], m.group(0))
                found.append(RawFact(*(collapse_ws(p) for p in parts)))
        return found
