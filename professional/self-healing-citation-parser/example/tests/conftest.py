"""Shared builders. Everything is offline: a fake network and replayed or inline model output."""

from pathlib import Path

import pytest

from citeheal.fakes import FakeFetcher, FakeSearch
from citeheal.healer import Healer
from citeheal.interfaces import LLMClient, LLMRequest
from citeheal.parsers import BracketParser
from citeheal.registry import ParserRegistry
from citeheal.resolver import Resolver
from citeheal.sandbox import SubprocessSandbox
from citeheal.store import ParserStore

FIXTURES = Path(__file__).parents[1] / "fixtures"
DASH_PARSER = (FIXTURES / "llm" / "write_parser" / "beta-1.txt").read_text(encoding="utf-8")


def block(name: str) -> str:
    return (FIXTURES / "blocks" / f"{name}.txt").read_text(encoding="utf-8")


def fenced(code: str) -> str:
    return f"```python\n{code}\n```"


class ScriptedLLM(LLMClient):
    """Returns canned replies in order and keeps every request."""

    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.calls: list[LLMRequest] = []

    def complete(self, request: LLMRequest) -> str:
        self.calls.append(request)
        if not self.replies:
            raise AssertionError(f"unexpected extra model call: {request.purpose}")
        return self.replies.pop(0)


class Stack:
    """A resolver wired to fakes, with the pieces exposed for assertions."""

    def __init__(self, tmp_path: Path, pages: dict, search: dict, llm: LLMClient) -> None:
        self.fetcher = FakeFetcher(pages)
        self.search = FakeSearch(search)
        self.llm = llm
        self.sandbox = SubprocessSandbox(timeout=2.0)
        self.store = ParserStore(tmp_path / "parsers")
        self.registry = ParserRegistry([BracketParser()], self.store, self.sandbox)
        self.healer = Healer(llm, self.store, self.sandbox)
        self.resolver = Resolver(self.fetcher, self.search, llm, self.registry, self.healer)


@pytest.fixture
def make_stack(tmp_path):
    def build(pages=None, search=None, llm=None) -> Stack:
        return Stack(tmp_path, pages or {}, search or {}, llm or ScriptedLLM())

    return build
