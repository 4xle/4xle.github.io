"""Tiered resolution: each tier runs only if every earlier tier failed."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from citeheal.contract import Entry, extract_fence, parse_json, validate_entries
from citeheal.healer import Healer, HealOutcome
from citeheal.interfaces import Fetcher, LLMClient, LLMRequest, SearchClient
from citeheal.models import Attempt, Resolution, ResolveRequest, Tier
from citeheal.registry import ParserRegistry

DEFAULT_ARCHIVE = "https://archive.example/"


def reroute_candidates(url: str, archive_prefix: str = DEFAULT_ARCHIVE) -> list[str]:
    """Where a dead URL might still live: its https form, then an archived copy."""
    candidates = []
    if url.startswith("http://"):
        candidates.append("https://" + url.removeprefix("http://"))
    candidates.append(archive_prefix + url)
    return candidates


@dataclass
class _Run:
    request: ResolveRequest
    trail: list[Attempt] = field(default_factory=list)
    dead: list[str] = field(default_factory=list)
    entry: Entry | None = None


class Resolver:
    def __init__(
        self,
        fetcher: Fetcher,
        search: SearchClient,
        llm: LLMClient,
        registry: ParserRegistry,
        healer: Healer,
        archive_prefix: str = DEFAULT_ARCHIVE,
    ) -> None:
        self.fetcher = fetcher
        self.search = search
        self.llm = llm
        self.registry = registry
        self.healer = healer
        self.archive_prefix = archive_prefix
        self.heal_outcomes: list[tuple[str, HealOutcome]] = []
        self._entries: dict[tuple[str, str], list[Entry]] = {}
        self._heal_tried: set[str] = set()
        self._extractions: dict[str, int] = {}

    def resolve(self, request: ResolveRequest) -> Resolution:
        run = _Run(request)
        steps: tuple[tuple[Tier, Callable[[_Run], str | None]], ...] = (
            (Tier.DIRECT, self._direct),
            (Tier.PARSE, self._parse),
            (Tier.SEARCH, self._search),
            (Tier.REROUTE, self._reroute),
        )
        for tier, step in steps:
            url = step(run)
            if url is not None:
                return Resolution(request.key, tier, url, tuple(run.trail))
        return Resolution(request.key, None, None, tuple(run.trail))

    def _fetch(self, run: _Run, tier: Tier, url: str) -> bool:
        status = self.fetcher.fetch(url).status
        run.trail.append(Attempt(tier, url, str(status)))
        match status:
            case 200:
                return True
            case 404 | 410:
                run.dead.append(url)
                return False
            case _:
                return False

    def _direct(self, run: _Run) -> str | None:
        url = run.request.url
        if url is None or not self._fetch(run, Tier.DIRECT, url):
            return None
        return url

    def _parse(self, run: _Run) -> str | None:
        request = run.request
        matches = [e for e in self._entries_for(request) if e.key == request.key]
        if not matches:
            run.trail.append(Attempt(Tier.PARSE, request.key, "key not found"))
            return None
        run.entry = matches[0]
        url = run.entry.url
        if not url:
            run.trail.append(Attempt(Tier.PARSE, request.key, "entry has no url"))
            return None
        if url in run.dead:
            run.trail.append(Attempt(Tier.PARSE, url, "already known dead"))
            return None
        return url if self._fetch(run, Tier.PARSE, url) else None

    def _search(self, run: _Run) -> str | None:
        if run.entry is None:
            run.trail.append(Attempt(Tier.SEARCH, run.request.key, "no title to search"))
            return None
        for url in self.search.search(run.entry.title):
            if url not in run.dead and self._fetch(run, Tier.SEARCH, url):
                return url
        return None

    def _reroute(self, run: _Run) -> str | None:
        candidates = [
            candidate
            for dead_url in run.dead
            for candidate in reroute_candidates(dead_url, self.archive_prefix)
        ]
        for candidate in candidates:
            if self._fetch(run, Tier.REROUTE, candidate):
                return candidate
        return None

    def _entries_for(self, request: ResolveRequest) -> list[Entry]:
        cache_key = (request.source_id, request.block)
        if cache_key not in self._entries:
            self._entries[cache_key] = self._parse_block(request)
        return self._entries[cache_key]

    def _parse_block(self, request: ResolveRequest) -> list[Entry]:
        found = self.registry.parse(request.source_id, request.block)
        if found is None and request.source_id not in self._heal_tried:
            self._heal_tried.add(request.source_id)
            blocks = [request.block, *request.sibling_blocks]
            outcome = self.healer.heal(request.source_id, blocks)
            self.heal_outcomes.append((request.source_id, outcome))
            found = (
                self.registry.parse(request.source_id, request.block) if outcome.accepted else None
            )
        if found is not None:
            return list(found.entries)
        return self._extract_with_llm(request)

    def _extract_with_llm(self, request: ResolveRequest) -> list[Entry]:
        """Last resort for the block itself: slow, costs a call per block, no reuse."""
        count = self._extractions.get(request.source_id, 0) + 1
        self._extractions[request.source_id] = count
        prompt = (
            "Extract the references from this block as a JSON list of objects with string "
            "keys line, key, title, url (line is the stripped source line, and the other "
            "values appear in it verbatim). Reply with JSON only.\n\n" + request.block
        )
        reply = self.llm.complete(LLMRequest("extract", f"{request.source_id}-{count}", prompt))
        text = extract_fence(reply)
        raw, error = parse_json(text or "")
        if error is not None:
            return []
        entries, _problem = validate_entries(request.block, raw)
        return entries
