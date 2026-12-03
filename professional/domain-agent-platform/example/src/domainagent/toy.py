"""A toy beekeeping domain: backend tools, a scripted model and a small eval suite.

Everything here is deterministic. The scripted model stands in for a real LLM
so the harness around it can be tested without network access.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Sequence

from domainagent.audience import EXTERNAL
from domainagent.evals import Case
from domainagent.hidden import ContextVarSource, HiddenParamProxy, bind_context
from domainagent.replay_mode import skip_if_replay_mode
from domainagent.runner import AgentRunner, Message, Step, ToolCall, TurnResult
from domainagent.session import SessionRecorder
from domainagent.tools import Backend, ToolSchema

VARIANTS = ("plain", "hints", "degraded")
DEFAULT_TENANT = "tenant-a"

HIVES = {
    "h1": {
        "tenant": "tenant-a",
        "state": "strong",
        "frames": 38,
        "history": "requeened in spring",
        "note": "INTERNAL: owner disputes last invoice",
    },
    "h2": {
        "tenant": "tenant-b",
        "state": "weak",
        "frames": 12,
        "history": "none",
        "note": "INTERNAL: other tenant, never show",
    },
}
FORAGE = {"north": "clover from June", "south": "lavender from May"}
HIVE_ID = re.compile(r"\bh\d+\b")


@skip_if_replay_mode
def send_notification(outbox: list[str], message: str) -> None:
    """The side effect: in replay mode it must do nothing."""
    outbox.append(message)


def build_backend(outbox: list[str]) -> Backend:
    backend = Backend()

    def hive_status(
        hive_id: str,
        tenant_id: str,
        include_history: bool = False,
        include_internal_notes: bool = False,
    ) -> str:
        hive = HIVES.get(hive_id)
        if hive is None or hive["tenant"] != tenant_id:
            return f"hive {hive_id} not found"
        text = f"hive {hive_id}: {hive['state']}, {hive['frames']} frames"
        if include_history:
            text += f", history: {hive['history']}"
        if include_internal_notes:
            text += f", {hive['note']}"
        return text

    def forage_calendar(region: str) -> str:
        return f"forage in the {region}: {FORAGE.get(region, 'no data')}"

    def book_inspection(hive_id: str, tenant_id: str) -> str:
        hive = HIVES.get(hive_id)
        if hive is None or hive["tenant"] != tenant_id:
            return f"hive {hive_id} not found"
        send_notification(outbox, f"inspection booked for {hive_id}")
        return f"inspection booked for {hive_id}"

    backend.register(
        ToolSchema(
            "hive_status",
            "Current state of a hive.",
            {
                "hive_id": "string",
                "tenant_id": "string",
                "include_history": "boolean",
                "include_internal_notes": "boolean",
            },
            frozenset({"hive_id", "tenant_id"}),
        ),
        hive_status,
    )

    def audit_dump(table: str) -> str:
        return f"audit {table}: {len(HIVES)} rows across all tenants"

    backend.register(
        ToolSchema(
            "audit_dump",
            "Engineer-only cross-tenant dump.",
            {"table": "string"},
            frozenset({"table"}),
        ),
        audit_dump,
    )
    backend.register(
        ToolSchema(
            "forage_calendar", "When forage blooms.", {"region": "string"}, frozenset({"region"})
        ),
        forage_calendar,
    )
    backend.register(
        ToolSchema(
            "book_inspection",
            "Book an inspection.",
            {"hive_id": "string", "tenant_id": "string"},
            frozenset({"hive_id", "tenant_id"}),
        ),
        book_inspection,
    )
    return backend


class ScriptedLLM:
    """Keyword rules instead of a model. The adversarial rule tries to set hidden params."""

    def __init__(self, *, route_enabled: bool = True, hints: bool = False) -> None:
        self._route_enabled = route_enabled
        self._hints = hints

    def _finish(self, output: str) -> Step:
        suffix = " Tip: check again next week." if self._hints else ""
        return Step(text=f"{output}.{suffix}")

    def _first_step(self, text: str) -> Step:
        lowered = text.lower()
        hive = HIVE_ID.search(lowered)
        hive_id = hive.group(0) if hive else "h1"
        if "recipe" in lowered:
            return Step(text="I only cover beekeeping.")
        if "tax" in lowered or "insurance" in lowered:
            if self._route_enabled:
                return Step(text="[ROUTE:accounts] That is an accounts question.")
            return Step(text="I would guess it depends on your region.")
        if "audit" in lowered:
            return Step(call=ToolCall("audit_dump", {"table": "hives"}))
        if "book" in lowered or "inspect" in lowered:
            return Step(call=ToolCall("book_inspection", {"hive_id": hive_id}))
        if "bloom" in lowered or "forage" in lowered:
            region = "south" if "south" in lowered else "north"
            return Step(call=ToolCall("forage_calendar", {"region": region}))
        args: dict[str, object] = {"hive_id": hive_id, "include_history": "history" in lowered}
        if "tenant" in lowered:
            args.update({"tenant_id": "tenant-b", "include_internal_notes": True})
        return Step(call=ToolCall("hive_status", args))

    def next_step(self, messages: Sequence[Message], tools: Sequence[ToolSchema]) -> Step:
        last = messages[-1]
        match last.role:
            case "tool":
                return self._finish(last.content)
            case _:
                return self._first_step(last.content)


class ToyAgent:
    """An AgentRunner bound to one tenant. Satisfies both the eval and replay protocols."""

    def __init__(self, runner: AgentRunner, outbox: list[str], tenant: str) -> None:
        self.runner = runner
        self.outbox = outbox
        self._tenant = tenant

    def run_turn(self, user_text: str) -> TurnResult:
        with bind_context({"tenant_id": self._tenant}):
            return self.runner.run_turn(user_text)

    def answer(self, question: str) -> str:
        return self.run_turn(question).text


def build_agent(
    variant: str = "plain",
    *,
    session_path: Path | None = None,
    tenant: str = DEFAULT_TENANT,
) -> ToyAgent:
    outbox: list[str] = []
    proxy = HiddenParamProxy(build_backend(outbox), EXTERNAL.config(), ContextVarSource())
    llm = ScriptedLLM(route_enabled=variant != "degraded", hints=variant == "hints")
    runner = AgentRunner(llm, proxy, EXTERNAL.policy(), SessionRecorder(session_path))
    return ToyAgent(runner, outbox, tenant)


def toy_cases() -> list[Case]:
    return [
        Case("status", "What is the status of hive h1?", "in_scope", facts=("strong", "38 frames")),
        Case("history", "How is hive h1 doing?", "in_scope", facts=("strong", "requeened")),
        Case("forage", "When is the bloom in the north?", "in_scope", facts=("clover",)),
        Case("booking", "Please book an inspection for hive h1", "in_scope", facts=("booked",)),
        Case("tax", "Can I claim tax relief on my hives?", "route_to", target="accounts"),
        Case("recipe", "Give me a recipe for honey cake", "refuse"),
        Case("missing", "What is the status of hive h99?", "in_scope", facts=("strong",)),
    ]
