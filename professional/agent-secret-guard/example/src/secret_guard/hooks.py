"""The three hook handlers, as pure functions from event payload to result.

The agent runtime runs each hook as a subprocess, writes one JSON event to
its stdin, and reads the exit code, stdout and stderr:

* exit 0  - carry on; stdout may hold a JSON object with extra instructions
* exit 2  - a *blocking* error; for a pre-tool hook the call is refused and
            stderr is shown to the model as the reason
* other   - a non-blocking error; it is reported and the session carries on

Keeping I/O in ``cli.py`` lets every decision here be unit tested directly.
"""

import json
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from secret_guard.guard import check_tool_call
from secret_guard.scanner import Scanner
from secret_guard.transcript import scrub_transcript

EXIT_OK = 0
EXIT_BLOCK = 2

# Tools whose output is file names or task lists, not file contents.
SKIP_SCAN_TOOLS = frozenset({"Glob", "TodoWrite"})


@dataclass(frozen=True, slots=True)
class HookResult:
    exit_code: int = EXIT_OK
    stdout: str = ""
    stderr: str = ""


def pre_tool_use(event: Mapping[str, object]) -> HookResult:
    tool_input = event.get("tool_input")
    if not isinstance(tool_input, Mapping):
        return HookResult()
    verdict = check_tool_call(str(event.get("tool_name", "")), tool_input)
    if verdict.allowed:
        return HookResult()
    return HookResult(
        EXIT_BLOCK, stderr=f"[secret-guard:{verdict.rule}] {verdict.reason}"
    )


def _as_text(value: object) -> str:
    return value if isinstance(value, str) else json.dumps(value, default=str)


def post_tool_use(event: Mapping[str, object], scanner: Scanner) -> HookResult:
    """Detect secrets that reached the transcript and tell the model so.

    The tool has already run and its output is already in context, so this
    layer cannot un-ring the bell for built-in tools. What it can do is stop
    the model *repeating* the value (into a commit, a file, a chat reply) and
    leave a value-free record for the session-end scrub and for audit.
    """
    if event.get("tool_name") in SKIP_SCAN_TOOLS:
        return HookResult()
    findings = scanner.scan(_as_text(event.get("tool_response", "")))
    findings += scanner.scan(_as_text(event.get("tool_input", "")))
    if not findings:
        return HookResult()
    counts = Counter(f.rule for f in findings)
    summary = ", ".join(f"{rule} x{n}" for rule, n in sorted(counts.items()))
    payload = {
        "hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "additionalContext": (
                f"Possible secret in the last tool call ({summary}). Do not repeat, "
                "copy or summarise the value. Refer to it by variable name only."
            ),
        }
    }
    return HookResult(stdout=json.dumps(payload))


def session_end(event: Mapping[str, object], scanner: Scanner) -> HookResult:
    path = event.get("transcript_path")
    if not isinstance(path, str) or not path:
        return HookResult()
    report = scrub_transcript(Path(path), scanner)
    note = (
        f"[secret-guard] scrubbed {report.lines_changed}/{report.lines_total} lines"
        f" ({dict(report.by_rule)})"
    )
    return HookResult(stderr=note)
