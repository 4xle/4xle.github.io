"""The gateway: many backends behind three meta-tools.

An agent connected to the gateway sees only ``search_tools``, ``load_tools``,
``run_tool`` (and ``request_shutdown``). It discovers the rest on demand:

    search_tools("add two numbers")        -> short ranked table, no schemas
    load_tools(["calculator.add"])         -> full JSON Schema for just that tool
    run_tool("calculator.add", {"a": 2, "b": 3})
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any

from toolgate.backends import BackendError
from toolgate.catalogue import Backend, ToolSpec, object_schema
from toolgate.lifecycle import GatewayClosing, Lifecycle
from toolgate.ranking import HybridIndex
from toolgate.tabular import encode
from toolgate.text import HashingEmbedder

DEFAULT_MAX_RESULTS = 5
COMPRESS_THRESHOLD_CHARS = 200
TABLE_LEGEND = (
    "[table] '[n]{cols}:' then n rows of comma-separated cells; JSON where quoted.\n"
)

_STRING = {"type": "string"}

META_TOOLS: list[ToolSpec] = [
    ToolSpec(
        "gateway",
        "search_tools",
        "Find tools by describing the task in plain words. Returns names and one-line "
        "summaries ranked by relevance; call load_tools for parameters.",
        object_schema(
            {
                "query": {**_STRING, "description": "What you want to do."},
                "max_results": {"type": "integer", "minimum": 1, "maximum": 25},
            },
            ["query"],
        ),
    ),
    ToolSpec(
        "gateway",
        "load_tools",
        "Return the full input schema for the named tools so you can call them.",
        object_schema({"names": {"type": "array", "items": _STRING}}, ["names"]),
    ),
    ToolSpec(
        "gateway",
        "run_tool",
        "Execute a tool by its full name (backend.tool) with arguments matching its schema.",
        object_schema(
            {
                "name": _STRING,
                "arguments": {"type": "object"},
                "compress": {
                    "type": "boolean",
                    "description": "Tabular output (default true).",
                },
            },
            ["name", "arguments"],
        ),
    ),
    ToolSpec(
        "gateway",
        "request_shutdown",
        "Stop the shared gateway after in-flight calls finish. Requires the exact phrase.",
        object_schema({"confirmation": _STRING}, ["confirmation"]),
    ),
]


class ToolError(Exception):
    """A problem the agent can fix: unknown tool, bad arguments, backend refusal."""


@dataclass(frozen=True)
class ToolResult:
    text: str
    is_error: bool = False


class Gateway:
    def __init__(
        self,
        backends: Sequence[Backend],
        lifecycle: Lifecycle,
        embedder: HashingEmbedder | None = None,
    ) -> None:
        self._backends = {b.name: b for b in backends}
        self._specs = {spec.name: spec for b in backends for spec in b.tools()}
        self._index = HybridIndex(
            list(self._specs.values()), embedder or HashingEmbedder()
        )
        self.lifecycle = lifecycle

    @property
    def catalogue(self) -> list[ToolSpec]:
        return list(self._specs.values())

    def list_tools(self) -> list[dict[str, Any]]:
        """What the client sees at connect time: four small schemas, not 150."""
        return [_meta_as_mcp(spec) for spec in META_TOOLS]

    # --- meta-tools ------------------------------------------------------------

    def search_rows(self, query: str, max_results: int) -> list[dict[str, Any]]:
        hits = self._index.search(query, max_results)
        return [{"name": h.name, "score": h.score, "summary": h.summary} for h in hits]

    def search_tools(self, query: str, max_results: int = DEFAULT_MAX_RESULTS) -> str:
        return render(self.search_rows(query, max_results), compress=True)

    def load_tools(self, names: list[str]) -> str:
        unknown = [n for n in names if n not in self._specs]
        if unknown:
            raise ToolError(self._unknown_message(unknown[0]))
        return json.dumps(
            [self._specs[n].as_mcp_tool() for n in names], separators=(",", ":")
        )

    def run_tool(
        self, name: str, arguments: dict[str, Any], compress: bool = True
    ) -> str:
        if name not in self._specs:
            raise ToolError(self._unknown_message(name))
        spec = self._specs[name]
        missing = [p for p in spec.required if p not in arguments]
        if missing:
            raise ToolError(
                f"{name} is missing required argument(s): {', '.join(missing)}"
            )
        unexpected = sorted(
            set(arguments) - set(spec.input_schema.get("properties", {}))
        )
        if unexpected:
            raise ToolError(f"{name} does not accept: {', '.join(unexpected)}")
        try:
            output = self._backends[spec.backend].call(spec.tool, arguments)
        except BackendError as exc:
            raise ToolError(f"{spec.backend} refused {spec.tool}: {exc}") from exc
        return render(output, compress)

    # --- dispatch --------------------------------------------------------------

    def call(self, meta_tool: str, arguments: dict[str, Any]) -> ToolResult:
        """Error boundary for one client request: every failure becomes a readable result."""
        try:
            with self.lifecycle.call():
                return ToolResult(self._dispatch(meta_tool, arguments))
        except (ToolError, GatewayClosing) as exc:
            return ToolResult(str(exc), is_error=True)
        except (KeyError, TypeError, ValueError) as exc:
            return ToolResult(f"bad arguments for {meta_tool}: {exc!r}", is_error=True)

    def _dispatch(self, meta_tool: str, arguments: dict[str, Any]) -> str:
        if meta_tool == "search_tools":
            return self.search_tools(
                arguments["query"], arguments.get("max_results", DEFAULT_MAX_RESULTS)
            )
        if meta_tool == "load_tools":
            return self.load_tools(list(arguments["names"]))
        if meta_tool == "run_tool":
            return self.run_tool(
                arguments["name"],
                dict(arguments["arguments"]),
                arguments.get("compress", True),
            )
        if meta_tool == "request_shutdown":
            return json.dumps(
                asdict(self.lifecycle.request_shutdown(arguments["confirmation"]))
            )
        raise ToolError(
            f"unknown meta-tool {meta_tool!r}; use search_tools, load_tools or run_tool"
        )

    def _unknown_message(self, name: str) -> str:
        suggestions = [h.name for h in self._index.search(name.replace(".", " "), 3)]
        hint = f" Did you mean: {', '.join(suggestions)}?" if suggestions else ""
        return f"Unknown tool {name!r}.{hint}"


def render(data: Any, compress: bool) -> str:
    """JSON by default; header-once tables when asked and when it is worth it."""
    as_json = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
    match (compress, len(as_json)):
        case (False, _):
            return as_json
        case (_, size) if size < COMPRESS_THRESHOLD_CHARS:
            return as_json
        case _:
            tabular = encode(data)
            return TABLE_LEGEND + tabular if len(tabular) < len(as_json) else as_json


def _meta_as_mcp(spec: ToolSpec) -> dict[str, Any]:
    return {
        "name": spec.tool,
        "description": spec.description,
        "inputSchema": spec.input_schema,
    }
