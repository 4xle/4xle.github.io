"""Two toy backends with real behaviour, plus a synthetic fleet for scale.

``CalculatorBackend`` and ``NotesBackend`` actually execute. ``SyntheticBackend``
only exists to make the catalogue the size real gateways deal with (well over a
hundred tools), so the token arithmetic in ``toolgate.report`` is meaningful.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from toolgate.catalogue import JsonSchema, ToolSpec, object_schema

_NUMBER: JsonSchema = {"type": "number", "description": "A finite number."}


class BackendError(Exception):
    """A backend refused or failed a call; the message is safe to show an agent."""


class CalculatorBackend:
    name = "calculator"

    _BINARY = {
        "add": ("Add two numbers. Returns a + b.", lambda a, b: a + b),
        "subtract": (
            "Subtract one number from another. Returns a - b.",
            lambda a, b: a - b,
        ),
        "multiply": (
            "Multiply two numbers. Returns the product a * b.",
            lambda a, b: a * b,
        ),
        "divide": (
            "Divide one number by another. Fails when b is zero.",
            lambda a, b: a / b,
        ),
        "power": ("Raise a number to a power. Returns a ** b.", lambda a, b: a**b),
    }

    def tools(self) -> list[ToolSpec]:
        binary = [
            ToolSpec(
                self.name,
                tool,
                description,
                object_schema({"a": _NUMBER, "b": _NUMBER}, ["a", "b"]),
            )
            for tool, (description, _) in self._BINARY.items()
        ]
        sqrt = ToolSpec(
            self.name,
            "sqrt",
            "Square root of a non-negative number. Fails for negative input.",
            object_schema({"x": _NUMBER}, ["x"]),
        )
        return [*binary, sqrt]

    def call(self, tool: str, arguments: dict[str, Any]) -> Any:
        if tool == "sqrt":
            x = float(arguments["x"])
            if x < 0:
                raise BackendError("sqrt is undefined for negative numbers")
            return {"result": math.sqrt(x)}
        if tool not in self._BINARY:
            raise BackendError(f"calculator has no tool {tool!r}")
        a, b = float(arguments["a"]), float(arguments["b"])
        if tool == "divide" and b == 0:
            raise BackendError("division by zero")
        return {"result": self._BINARY[tool][1](a, b)}


@dataclass
class Note:
    id: str
    title: str
    body: str
    tags: list[str] = field(default_factory=list)


class NotesBackend:
    name = "notes"

    def __init__(self) -> None:
        self._notes: dict[str, Note] = {}

    def tools(self) -> list[ToolSpec]:
        text = {"type": "string"}
        return [
            ToolSpec(
                self.name,
                "create_note",
                "Create a note with a title, body and optional tags. Returns the new note id.",
                object_schema(
                    {
                        "title": {**text, "description": "Short title shown in lists."},
                        "body": {
                            **text,
                            "description": "Free text content of the note.",
                        },
                        "tags": {
                            "type": "array",
                            "items": text,
                            "description": "Labels.",
                        },
                    },
                    ["title", "body"],
                ),
            ),
            ToolSpec(
                self.name,
                "list_notes",
                "List every note with its id, title and tags. Bodies are omitted.",
                object_schema({}, []),
            ),
            ToolSpec(
                self.name,
                "get_note",
                "Fetch one note by id, including its full body.",
                object_schema(
                    {"id": {**text, "description": "Note id, e.g. note-001."}}, ["id"]
                ),
            ),
            ToolSpec(
                self.name,
                "search_notes",
                "Find notes whose title or body contains a phrase. Case-insensitive.",
                object_schema(
                    {"phrase": {**text, "description": "Text to look for."}}, ["phrase"]
                ),
            ),
            ToolSpec(
                self.name,
                "delete_note",
                "Delete a note by id. Fails if the id does not exist.",
                object_schema(
                    {"id": {**text, "description": "Note id to remove."}}, ["id"]
                ),
            ),
        ]

    def call(self, tool: str, arguments: dict[str, Any]) -> Any:
        if tool == "create_note":
            note_id = f"note-{len(self._notes) + 1:03d}"
            self._notes[note_id] = Note(
                note_id,
                arguments["title"],
                arguments["body"],
                list(arguments.get("tags", [])),
            )
            return {"id": note_id}
        if tool == "list_notes":
            return [
                {"id": n.id, "title": n.title, "tags": n.tags}
                for n in self._notes.values()
            ]
        if tool == "search_notes":
            phrase = arguments["phrase"].lower()
            return [
                {"id": n.id, "title": n.title}
                for n in self._notes.values()
                if phrase in n.title.lower() or phrase in n.body.lower()
            ]
        if tool in ("get_note", "delete_note"):
            note_id = arguments["id"]
            if note_id not in self._notes:
                raise BackendError(f"no note with id {note_id!r}")
            if tool == "delete_note":
                del self._notes[note_id]
                return {"deleted": note_id}
            note = self._notes[note_id]
            return {
                "id": note.id,
                "title": note.title,
                "body": note.body,
                "tags": note.tags,
            }
        raise BackendError(f"notes has no tool {tool!r}")


# --- synthetic fleet ---------------------------------------------------------

_DOMAINS: dict[str, tuple[str, str]] = {
    # backend name: (entity, one-line purpose)
    "calendar": ("event", "calendar events and meeting schedules"),
    "tickets": ("ticket", "bug and issue tracking for engineering teams"),
    "files": ("file", "shared documents and folders"),
    "email": ("message", "a shared team inbox"),
    "metrics": ("dashboard", "service metrics, charts and alert thresholds"),
    "deploys": ("release", "build pipelines and production releases"),
    "chat": ("thread", "team chat channels and direct messages"),
    "wiki": ("page", "the internal knowledge base"),
    "maps": ("layer", "map layers, places and routing"),
    "billing": ("invoice", "customer invoices and payments"),
}

_VERBS: dict[str, tuple[str, list[str]]] = {
    # verb: (description template, parameter names)
    "list": (
        "List {entity}s in {purpose}, newest first, with paging.",
        ["limit", "cursor"],
    ),
    "get": ("Fetch a single {entity} from {purpose} by id.", ["id"]),
    "create": ("Create a new {entity} in {purpose}.", ["title", "body", "owner"]),
    "update": (
        "Update fields on an existing {entity} in {purpose}.",
        ["id", "title", "body"],
    ),
    "delete": ("Permanently delete a {entity} from {purpose}.", ["id"]),
    "search": ("Full-text search over {entity}s in {purpose}.", ["query", "limit"]),
    "export": ("Export {entity}s from {purpose} as CSV.", ["since", "until"]),
    "archive": (
        "Archive a {entity} in {purpose} so it stops appearing in lists.",
        ["id"],
    ),
    "comment": ("Add a comment to a {entity} in {purpose}.", ["id", "body"]),
    "assign": ("Assign a {entity} in {purpose} to a person.", ["id", "owner"]),
    "share": ("Share a {entity} from {purpose} with a group.", ["id", "group", "role"]),
    "history": ("Show the change history of a {entity} in {purpose}.", ["id", "limit"]),
    "subscribe": (
        "Subscribe to change notifications for a {entity} in {purpose}.",
        ["id"],
    ),
    "stats": (
        "Summary statistics for {entity}s in {purpose} over a date range.",
        ["since", "until"],
    ),
}

_PARAMS: dict[str, JsonSchema] = {
    "id": {
        "type": "string",
        "description": "Stable identifier returned by list or search.",
    },
    "limit": {
        "type": "integer",
        "minimum": 1,
        "maximum": 200,
        "description": "Page size.",
    },
    "cursor": {"type": "string", "description": "Opaque cursor from a previous page."},
    "title": {"type": "string", "description": "Human-readable title."},
    "body": {"type": "string", "description": "Main text content, Markdown allowed."},
    "owner": {"type": "string", "description": "Username of the responsible person."},
    "query": {
        "type": "string",
        "description": "Search terms; quotes for exact phrases.",
    },
    "since": {
        "type": "string",
        "format": "date",
        "description": "Inclusive start date.",
    },
    "until": {"type": "string", "format": "date", "description": "Exclusive end date."},
    "group": {"type": "string", "description": "Group or team name."},
    "role": {
        "type": "string",
        "enum": ["viewer", "editor", "admin"],
        "description": "Access.",
    },
}


class SyntheticBackend:
    """A backend whose tools are generated from a template. Calls echo their input."""

    def __init__(self, name: str) -> None:
        self.name = name
        self._entity, self._purpose = _DOMAINS[name]

    def tools(self) -> list[ToolSpec]:
        specs = []
        for verb, (template, params) in _VERBS.items():
            description = template.format(entity=self._entity, purpose=self._purpose)
            required = [p for p in params if p in ("id", "query", "title")]
            schema = object_schema({p: _PARAMS[p] for p in params}, required)
            specs.append(
                ToolSpec(self.name, f"{verb}_{self._entity}", description, schema)
            )
        return specs

    def call(self, tool: str, arguments: dict[str, Any]) -> Any:
        return {"backend": self.name, "tool": tool, "echo": arguments}


def synthetic_fleet() -> list[SyntheticBackend]:
    return [SyntheticBackend(name) for name in _DOMAINS]


def demo_backends() -> list[CalculatorBackend | NotesBackend | SyntheticBackend]:
    """The two working backends plus ten synthetic ones: 151 tools in total."""
    return [CalculatorBackend(), NotesBackend(), *synthetic_fleet()]
