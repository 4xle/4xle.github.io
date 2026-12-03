"""Token arithmetic: eager schema dump versus search -> load -> run.

Run with ``uv run python -m toolgate.report``. Every number is computed from the
catalogue in this package using ``toolgate.tokens.estimate_tokens``; a plain
characters/4 estimate is printed alongside as a cross-check.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from toolgate.backends import NotesBackend, demo_backends
from toolgate.gateway import Gateway, render
from toolgate.lifecycle import Lifecycle
from toolgate.tokens import estimate_tokens

TASK_QUERY = "add two numbers"
TASK_TOOL = "calculator.add"
TASK_ARGS = {"a": 19, "b": 23}


@dataclass(frozen=True)
class Cost:
    label: str
    text: str

    @property
    def tokens(self) -> int:
        return estimate_tokens(self.text)

    @property
    def chars_over_four(self) -> int:
        return -(-len(self.text) // 4)


def _compact(data: object) -> str:
    return json.dumps(data, separators=(",", ":"))


def economics() -> dict[str, object]:
    gateway = Gateway(demo_backends(), Lifecycle(on_stopped=lambda: None))
    eager = Cost(
        "eager: every schema up front",
        _compact([s.as_mcp_tool() for s in gateway.catalogue]),
    )
    lazy_steps = [
        Cost("meta-tool schemas", _compact(gateway.list_tools())),
        Cost(
            "search_tools result",
            gateway.call("search_tools", {"query": TASK_QUERY}).text,
        ),
        Cost(
            "load_tools result", gateway.call("load_tools", {"names": [TASK_TOOL]}).text
        ),
        Cost(
            "run_tool result",
            gateway.call("run_tool", {"name": TASK_TOOL, "arguments": TASK_ARGS}).text,
        ),
    ]
    lazy_total = sum(c.tokens for c in lazy_steps)
    return {
        "tools": len(gateway.catalogue),
        "eager": eager,
        "lazy_steps": lazy_steps,
        "lazy_total": lazy_total,
        "saving": 1 - lazy_total / eager.tokens,
    }


def compression() -> list[tuple[str, int, int]]:
    """(label, json tokens, tabular tokens) for list-shaped outputs."""
    gateway = Gateway(demo_backends(), Lifecycle(on_stopped=lambda: None))
    search_rows = gateway.search_rows("create a new record", 10)
    notes = NotesBackend()
    for i in range(20):
        notes.call(
            "create_note",
            {
                "title": f"Note {i + 1}",
                "body": "x",
                "tags": ["home", "later"] if i % 2 else [],
            },
        )
    listing = notes.call("list_notes", {})
    out = []
    for label, data in (
        ("search_tools, 10 hits", search_rows),
        ("list_notes, 20 notes", listing),
    ):
        out.append(
            (
                label,
                estimate_tokens(_compact(data)),
                estimate_tokens(render(data, True)),
            )
        )
    return out


def main() -> None:
    result = economics()
    eager: Cost = result["eager"]  # type: ignore[assignment]
    print(f"Catalogue: {result['tools']} tools\n")
    print(
        f"{eager.label:<34}{eager.tokens:>8} tokens  (chars/4: {eager.chars_over_four})"
    )
    for step in result["lazy_steps"]:  # type: ignore[attr-defined]
        print(
            f"  lazy {step.label:<28}{step.tokens:>8} tokens  (chars/4: {step.chars_over_four})"
        )
    print(f"{'lazy total':<34}{result['lazy_total']:>8} tokens")
    print(f"saving: {result['saving']:.1%}\n")
    for label, as_json, tabular in compression():
        print(
            f"{label:<26} json {as_json:>5}  tabular {tabular:>5}  saving {1 - tabular / as_json:.1%}"
        )


if __name__ == "__main__":
    main()
