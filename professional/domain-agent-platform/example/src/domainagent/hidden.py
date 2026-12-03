"""The hidden-parameter proxy.

Some tool arguments must never be visible to, or settable by, the model: the
tenant the request belongs to, or a safety default such as "leave out bulky
fields". The proxy removes them from the schema the model sees and fills them
in on the server side, from request context or from static defaults.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Collection, Iterator, Mapping, Protocol

from domainagent.tools import Backend, ToolSchema

request_context: ContextVar[Mapping[str, Any] | None] = ContextVar("request_context", default=None)


@contextmanager
def bind_context(values: Mapping[str, Any]) -> Iterator[None]:
    token = request_context.set(dict(values))
    try:
        yield
    finally:
        request_context.reset(token)


class ContextSource(Protocol):
    def resolve(self, names: Collection[str]) -> dict[str, Any]: ...


class ContextVarSource:
    """Resolve hidden names from the request-scoped context variable."""

    def resolve(self, names: Collection[str]) -> dict[str, Any]:
        context = request_context.get() or {}
        return {name: context[name] for name in names if context.get(name) is not None}


@dataclass(frozen=True)
class HiddenParamConfig:
    hidden: frozenset[str]
    defaults: Mapping[str, Any] = field(default_factory=dict)
    tool_defaults: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)


class HiddenParamProxy:
    def __init__(self, backend: Backend, config: HiddenParamConfig, source: ContextSource) -> None:
        self._backend = backend
        self._config = config
        self._source = source

    def visible_schemas(self) -> list[ToolSchema]:
        hidden = self._config.hidden
        return [
            ToolSchema(
                name=schema.name,
                description=schema.description,
                params={k: v for k, v in schema.params.items() if k not in hidden},
                required=frozenset(k for k in schema.required if k not in hidden),
            )
            for schema in self._backend.schemas()
        ]

    def build_args(self, tool: str, model_args: Mapping[str, Any]) -> dict[str, Any]:
        """Merge in a fixed order. Later layers win: defaults, model input, context."""
        schema = self._backend.schema(tool)
        declared = set(schema.params) if schema is not None else set()
        config = self._config
        layered = {**config.defaults, **config.tool_defaults.get(tool, {})}
        # Defaults, hidden ones included, only for parameters this tool declares.
        defaults = {k: v for k, v in layered.items() if k in declared}
        # None means "not provided"; False, 0 and "" are real values. Hidden names are
        # stripped whatever the model sent.
        supplied = {k: v for k, v in model_args.items() if v is not None and k not in config.hidden}
        injected = self._source.resolve(config.hidden & declared)
        return {**defaults, **supplied, **injected}

    def problems(self, tool: str, model_args: Mapping[str, Any]) -> list[str]:
        return self._backend.problems(tool, self.build_args(tool, model_args))

    def call(self, tool: str, model_args: Mapping[str, Any]) -> str:
        return self._backend.call(tool, self.build_args(tool, model_args))
