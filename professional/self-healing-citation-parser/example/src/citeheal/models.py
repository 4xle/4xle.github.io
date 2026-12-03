"""Plain records shared by the resolver and the CLI."""

from __future__ import annotations

import enum
from dataclasses import dataclass


class Tier(enum.Enum):
    DIRECT = "direct fetch"
    PARSE = "parse reference block"
    SEARCH = "web search"
    REROUTE = "re-route 404"


@dataclass(frozen=True)
class ResolveRequest:
    """Resolve one reference ``key`` cited in ``block``.

    ``sibling_blocks`` are other blocks from the same source. The healer needs them
    to hold some back from the model.
    """

    source_id: str
    key: str
    block: str
    url: str | None = None
    sibling_blocks: tuple[str, ...] = ()


@dataclass(frozen=True)
class Attempt:
    tier: Tier
    target: str
    outcome: str


@dataclass(frozen=True)
class Resolution:
    key: str
    tier: Tier | None
    url: str | None
    trail: tuple[Attempt, ...]

    @property
    def resolved(self) -> bool:
        return self.url is not None
