"""Conversation replay: build a scrubbed fixture from a session log, replay it, diff per turn."""

from __future__ import annotations

import difflib
from dataclasses import dataclass
from typing import Any, Protocol

from domainagent.replay_mode import replay_mode_on
from domainagent.runner import TurnResult
from domainagent.scrub import Pseudonymiser


class TurnRunner(Protocol):
    def run_turn(self, user_text: str) -> TurnResult: ...


@dataclass(frozen=True)
class TurnDiff:
    index: int
    tools_match: bool
    similarity: float
    prod_tools: tuple[str, ...]
    dev_tools: tuple[str, ...]


def fixture_from_session(
    records: list[dict[str, Any]],
    pseud: Pseudonymiser,
    *,
    conversation_id: str,
    account_id: str,
    email: str,
) -> dict[str, Any]:
    """Group session records into turns. Identifiers and free text are scrubbed on the way."""
    turns: dict[int, dict[str, Any]] = {}
    for record in records:
        turn = turns.setdefault(record["turn"], {"index": record["turn"], "tools": []})
        match record["kind"]:
            case "user":
                turn["prompt"] = pseud.text(record["text"])
            case "assistant":
                turn["response"] = pseud.text(record["text"])
            case "tool_call":
                turn["tools"].append(record["name"])
            case _:
                continue
    ordered = [turns[key] for key in sorted(turns)]
    complete = [t for t in ordered if "prompt" in t and "response" in t]
    return {
        "id": pseud.token(conversation_id, "conv"),
        "account_id": pseud.token(account_id),
        "email": pseud.email(email),
        "turns": complete,
    }


def similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b).ratio()


def replay_fixture(fixture: dict[str, Any], runner: TurnRunner) -> list[TurnDiff]:
    """Run every recorded prompt through ``runner`` with side effects suppressed."""
    diffs = []
    with replay_mode_on():
        for turn in fixture["turns"]:
            result = runner.run_turn(turn["prompt"])
            diffs.append(
                TurnDiff(
                    index=turn["index"],
                    tools_match=list(turn["tools"]) == result.tools,
                    similarity=similarity(turn["response"], result.text),
                    prod_tools=tuple(turn["tools"]),
                    dev_tools=tuple(result.tools),
                )
            )
    return diffs


def format_diffs(diffs: list[TurnDiff]) -> str:
    lines = [f"{'turn':<5} {'tools':<9} {'similarity':>10}"]
    for d in diffs:
        verdict = "same" if d.tools_match else "DIFFERENT"
        lines.append(f"{d.index:<5} {verdict:<9} {d.similarity:>10.2f}")
    return "\n".join(lines)
