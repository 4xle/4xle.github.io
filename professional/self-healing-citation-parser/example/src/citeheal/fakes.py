"""Offline stand-ins for the network, driven by a JSON world description."""

from __future__ import annotations

import json
from pathlib import Path

from citeheal.interfaces import Fetcher, FetchResponse, SearchClient


class FakeFetcher(Fetcher):
    """Status 200 for URLs in ``pages``, 404 for everything else. Records every call."""

    def __init__(self, pages: dict[str, int]) -> None:
        self.pages = pages
        self.calls: list[str] = []

    def fetch(self, url: str) -> FetchResponse:
        self.calls.append(url)
        return FetchResponse(self.pages.get(url, 404), url)


class FakeSearch(SearchClient):
    def __init__(self, results: dict[str, list[str]]) -> None:
        self.results = results
        self.calls: list[str] = []

    def search(self, query: str) -> list[str]:
        self.calls.append(query)
        return list(self.results.get(query, []))


def load_world(path: Path) -> tuple[FakeFetcher, FakeSearch]:
    world = json.loads(path.read_text(encoding="utf-8"))
    return FakeFetcher(world["pages"]), FakeSearch(world["search"])
