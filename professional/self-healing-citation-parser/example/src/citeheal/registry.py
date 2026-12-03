"""Choose a parser for a block: built-ins first, then the source's persisted parser."""

from __future__ import annotations

from citeheal.contract import ParseResult, coverage
from citeheal.generated import SandboxedParser
from citeheal.parsers import BlockParser
from citeheal.safety import check_source
from citeheal.sandbox import Sandbox
from citeheal.store import ParserStore, valid_source_id


class ParserRegistry:
    def __init__(
        self,
        builtins: list[BlockParser],
        store: ParserStore,
        sandbox: Sandbox,
        threshold: float = 0.75,
    ) -> None:
        self.builtins = builtins
        self.store = store
        self.sandbox = sandbox
        self.threshold = threshold

    def parse(self, source_id: str, block: str) -> ParseResult | None:
        """Return a result whose coverage clears the threshold, or None (needs healing)."""
        best = self._best_builtin(block)
        if best is not None:
            return best
        return self._persisted(source_id, block)

    def _best_builtin(self, block: str) -> ParseResult | None:
        results = []
        for parser in self.builtins:
            entries = parser.parse(block)
            results.append(ParseResult(parser.name, tuple(entries), coverage(block, entries)))
        ranked = sorted(results, key=lambda r: r.coverage, reverse=True)
        if ranked and ranked[0].coverage >= self.threshold:
            return ranked[0]
        return None

    def _persisted(self, source_id: str, block: str) -> ParseResult | None:
        if not valid_source_id(source_id):
            return None
        code = self.store.load(source_id)
        # The file on disk is untrusted too: screen it again before every use.
        if code is None or check_source(code):
            return None
        parser = SandboxedParser(f"generated:{source_id}", code, self.sandbox)
        entries = parser.parse(block)
        score = coverage(block, entries)
        if score < self.threshold:
            return None
        return ParseResult(parser.name, tuple(entries), score)
