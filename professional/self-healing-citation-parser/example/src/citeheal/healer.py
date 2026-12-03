"""The self-healing loop: ask for parser code, then refuse it unless it earns its place.

Acceptance needs, in order: a code block in the reply, a clean AST screen, a sandbox
run that finishes, well-formed output, and host-computed coverage at or above the
threshold on the visible blocks AND on every held-out block. Held-out blocks never
appear in a prompt.
"""

from __future__ import annotations

from dataclasses import dataclass

from citeheal.contract import coverage, extract_fence, validate_entries
from citeheal.interfaces import LLMClient, LLMRequest
from citeheal.safety import check_source
from citeheal.sandbox import Sandbox, SandboxStatus
from citeheal.store import ParserStore

CONTRACT = """\
Write a Python module that parses a block of references.
Rules:
- Import only `re` and `typing`. No file, network, process or introspection access.
- Define NAME = "<short identifier>" at module level.
- Define one function `parse(block: str) -> list[dict]`.
- Each dict has exactly the string keys line, key, title, url.
  `line` is the stripped source line, and key, title and url must appear in it verbatim.
  Use "" for url when the line has none. Skip lines you do not recognise.
Reply with one ```python fenced block and nothing else.
"""


@dataclass(frozen=True)
class HealOutcome:
    accepted: bool
    reason: str
    attempts: int
    visible_coverage: float = 0.0
    held_out_coverage: float = 0.0


@dataclass(frozen=True)
class _Verdict:
    code: str | None
    reason: str | None
    visible: float = 0.0
    held_out: float = 0.0


def split_blocks(blocks: list[str], visible: int) -> tuple[list[str], list[str]]:
    return blocks[:visible], blocks[visible:]


def build_prompt(visible_blocks: list[str], feedback: str | None) -> str:
    parts = [CONTRACT]
    for index, block in enumerate(visible_blocks, start=1):
        parts.append(f"Example block {index}:\n{block.rstrip()}\n")
    if feedback is not None:
        parts.append(f"Your previous attempt was rejected: {feedback}\nFix that and try again.")
    return "\n".join(parts)


class Healer:
    def __init__(
        self,
        llm: LLMClient,
        store: ParserStore,
        sandbox: Sandbox,
        threshold: float = 0.75,
        visible_blocks: int = 1,
        max_attempts: int = 2,
    ) -> None:
        self.llm = llm
        self.store = store
        self.sandbox = sandbox
        self.threshold = threshold
        self.visible_blocks = visible_blocks
        self.max_attempts = max_attempts

    def heal(self, source_id: str, blocks: list[str]) -> HealOutcome:
        visible, held_out = split_blocks(blocks, self.visible_blocks)
        if len(visible) < self.visible_blocks or not held_out:
            return HealOutcome(False, "need at least one held-out block", 0)
        feedback: str | None = None
        verdict = _Verdict(None, "no attempt made")
        for attempt in range(1, self.max_attempts + 1):
            prompt = build_prompt(visible, feedback)
            request = LLMRequest("write_parser", f"{source_id}-{attempt}", prompt)
            verdict = self._judge(self.llm.complete(request), visible, held_out)
            if verdict.code is not None:
                self.store.save(source_id, verdict.code)
                return HealOutcome(True, "accepted", attempt, verdict.visible, verdict.held_out)
            feedback = verdict.reason
        reason = verdict.reason or "rejected"
        return HealOutcome(False, reason, self.max_attempts, verdict.visible, verdict.held_out)

    def _judge(self, reply: str, visible: list[str], held_out: list[str]) -> _Verdict:
        code = extract_fence(reply)
        if code is None:
            return _Verdict(None, "the reply had no complete code block")
        findings = check_source(code)
        if findings:
            first = findings[0]
            return _Verdict(None, f"static check: {first.rule} at line {first.line}")
        result = self.sandbox.run(code, [*visible, *held_out])
        if result.status is not SandboxStatus.OK:
            return _Verdict(None, f"sandbox: {result.status.value}")
        return self._score(code, result.outputs, visible, held_out)

    def _score(
        self, code: str, outputs: tuple, visible: list[str], held_out: list[str]
    ) -> _Verdict:
        blocks = [*visible, *held_out]
        if len(outputs) != len(blocks):
            return _Verdict(None, "malformed output: one result per block expected")
        scores = []
        for block, raw in zip(blocks, outputs):
            entries, error = validate_entries(block, raw)
            if error is not None:
                return _Verdict(None, f"malformed output: {error}")
            scores.append(coverage(block, entries))
        split = len(visible)
        seen, unseen = min(scores[:split]), min(scores[split:])
        if min(seen, unseen) < self.threshold:
            # Aggregate only: naming the failing held-out lines would leak them.
            return _Verdict(
                None, "coverage too low on the example or on unseen blocks", seen, unseen
            )
        return _Verdict(code, None, seen, unseen)
