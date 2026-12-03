"""Tool schemas, an in-memory backend that rejects bad calls, and the tool policy."""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Mapping, Sequence


class BackendError(Exception):
    """Raised when a backend call is malformed, the way a strict HTTP API answers 400."""


class Decision(Enum):
    ALLOW = "allow"
    DENY = "deny"


@dataclass(frozen=True)
class ToolSchema:
    name: str
    description: str
    params: Mapping[str, str]
    required: frozenset[str] = frozenset()


def _matches(patterns: Sequence[str], name: str) -> bool:
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns)


@dataclass(frozen=True)
class ToolPolicy:
    """Two lists with different jobs.

    ``allowed`` is a pre-approval list: a match skips any prompt. It is not a
    restriction. ``disallowed`` is a hard deny and always wins. In a headless
    runner with permissive mode on, a tool that is in neither list is allowed,
    so an empty ``allowed`` list restricts nothing.
    """

    allowed: tuple[str, ...] = ()
    disallowed: tuple[str, ...] = ()

    def decide(self, name: str, *, permissive: bool = True) -> Decision:
        if _matches(self.disallowed, name):
            return Decision.DENY
        if _matches(self.allowed, name):
            return Decision.ALLOW
        match permissive:
            case True:
                return Decision.ALLOW
            case _:
                return Decision.DENY

    def visible(self, names: Sequence[str]) -> list[str]:
        """Names the model is shown: only a hard deny hides a tool."""
        return [name for name in names if not _matches(self.disallowed, name)]

    def restricted_to(self, universe: Sequence[str]) -> ToolPolicy:
        """A policy that really restricts: deny the complement of ``allowed``."""
        outside = tuple(name for name in universe if not _matches(self.allowed, name))
        return ToolPolicy(allowed=self.allowed, disallowed=self.disallowed + outside)


class Backend:
    """Registry of tools. Calls are validated before the handler runs (look before you leap)."""

    def __init__(self) -> None:
        self._tools: dict[str, tuple[ToolSchema, Callable[..., str]]] = {}

    def register(self, schema: ToolSchema, handler: Callable[..., str]) -> None:
        self._tools[schema.name] = (schema, handler)

    def schemas(self) -> list[ToolSchema]:
        return [schema for schema, _ in self._tools.values()]

    def schema(self, name: str) -> ToolSchema | None:
        entry = self._tools.get(name)
        return entry[0] if entry is not None else None

    def problems(self, name: str, args: Mapping[str, Any]) -> list[str]:
        entry = self._tools.get(name)
        if entry is None:
            return [f"404 unknown tool: {name}"]
        schema = entry[0]
        found = [
            f"400 unexpected argument: {key}" for key in sorted(set(args) - set(schema.params))
        ]
        found += [f"400 missing argument: {key}" for key in sorted(schema.required - set(args))]
        return found

    def call(self, name: str, args: Mapping[str, Any]) -> str:
        found = self.problems(name, args)
        if found:
            raise BackendError("; ".join(found))
        return self._tools[name][1](**args)
