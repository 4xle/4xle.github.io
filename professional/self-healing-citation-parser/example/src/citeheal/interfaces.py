"""Injection points: everything that touches the outside world sits behind one of these."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class FetchResponse:
    """The only facts the resolver uses about a fetch."""

    status: int
    url: str


class Fetcher(ABC):
    @abstractmethod
    def fetch(self, url: str) -> FetchResponse:
        """Return the HTTP status for ``url``. Never raises for a missing page."""


class SearchClient(ABC):
    @abstractmethod
    def search(self, query: str) -> list[str]:
        """Return candidate URLs, best first."""


@dataclass(frozen=True)
class LLMRequest:
    """One model call. ``key`` names the call so a replay client can find its recording."""

    purpose: str
    key: str
    prompt: str


class LLMClient(ABC):
    @abstractmethod
    def complete(self, request: LLMRequest) -> str:
        """Return the model's text for ``request``."""
