"""Mechanical span anchoring: find the model's quote inside the stored section text.

Order: exact substring, then whitespace-insensitive match mapped back to the original
offsets. An optional LLM fallback exists behind an interface and is off by default.
"""

from abc import abstractmethod

from docgraph.embed import Model
from docgraph.models import Span


class AnchorFallback(Model):
    name = "anchor-llm"

    @abstractmethod
    def locate(self, text: str, quote: str) -> tuple[int, int] | None:
        """Return (start, end) offsets in ``text``, or None."""


class StubFallback(AnchorFallback):
    """Case-insensitive search; a stand-in for a model asked to find the passage."""

    def locate(self, text: str, quote: str) -> tuple[int, int] | None:
        at = text.casefold().find(quote.casefold())
        if at < 0:
            return None
        return at, at + len(quote)


def _collapse_with_map(text: str) -> tuple[str, list[int]]:
    out: list[str] = []
    origin: list[int] = []
    prev_space = True
    for i, ch in enumerate(text):
        if ch.isspace() and prev_space:
            continue
        out.append(" " if ch.isspace() else ch)
        origin.append(i)
        prev_space = ch.isspace()
    if out and out[-1] == " ":
        out.pop()
        origin.pop()
    return "".join(out), origin


def anchor_quote(text: str, quote: str) -> Span | None:
    if not quote.strip():
        return None
    at = text.find(quote)
    if at >= 0:
        return Span(at, at + len(quote), "exact")
    flat, origin = _collapse_with_map(text)
    flat_quote, _ = _collapse_with_map(quote)
    hit = flat.find(flat_quote)
    if hit < 0 or not flat_quote:
        return None
    return Span(origin[hit], origin[hit + len(flat_quote) - 1] + 1, "normalised")
