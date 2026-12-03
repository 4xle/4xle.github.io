"""Tool specifications and the backend interface the gateway fronts."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

JsonSchema = dict[str, Any]


@dataclass(frozen=True)
class ToolSpec:
    """One tool exposed by a backend, addressed as ``<backend>.<tool>``."""

    backend: str
    tool: str
    description: str
    input_schema: JsonSchema

    @property
    def name(self) -> str:
        return f"{self.backend}.{self.tool}"

    @property
    def summary(self) -> str:
        """First sentence of the description: what search results show."""
        head, _, _ = self.description.partition(". ")
        return head.rstrip(".")

    @property
    def required(self) -> tuple[str, ...]:
        return tuple(self.input_schema.get("required", ()))

    def as_mcp_tool(self) -> dict[str, Any]:
        """The shape an MCP ``tools/list`` response would carry for this tool."""
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
        }


class Backend(Protocol):
    """Anything that can list its tools and execute one of them."""

    name: str

    def tools(self) -> list[ToolSpec]: ...

    def call(self, tool: str, arguments: dict[str, Any]) -> Any: ...


def object_schema(properties: dict[str, JsonSchema], required: list[str]) -> JsonSchema:
    """Build a JSON Schema object the way MCP servers usually publish one."""
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }
