"""Process entry point: ``secret-guard <pre-tool-use|post-tool-use|session-end>``.

Failure policy: a malformed event or an internal error exits 1, which the
runtime treats as a non-blocking error. The guard therefore *fails open*.
A guard that fails closed on its own bugs would refuse every tool call and
brick the session, and an operator who has to disable it to work loses all
three layers instead of one.
"""

import json
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from secret_guard import hooks
from secret_guard.known_values import (
    KnownSecrets,
    secret_values_from_dotenv,
    secret_values_from_environ,
)
from secret_guard.scanner import Scanner

EXIT_INTERNAL_ERROR = 1
DOTENV_VAR = "SECRET_GUARD_DOTENV"
USAGE = "usage: secret-guard <pre-tool-use|post-tool-use|session-end>"


def build_scanner(environ: Mapping[str, str]) -> Scanner:
    """Known values come from this process's environment, which the runtime
    passes through from the agent's own, plus any dotenv files listed in
    ``SECRET_GUARD_DOTENV`` (``os.pathsep``-separated)."""
    values = secret_values_from_environ(environ)
    for raw in environ.get(DOTENV_VAR, "").split(os.pathsep):
        if raw:
            values += secret_values_from_dotenv(Path(raw).expanduser())
    return Scanner(KnownSecrets.build(values))


def run(command: str, raw_event: str, environ: Mapping[str, str]) -> hooks.HookResult:
    try:
        event = json.loads(raw_event)
    except json.JSONDecodeError as exc:
        return hooks.HookResult(
            EXIT_INTERNAL_ERROR, stderr=f"[secret-guard] bad event JSON: {exc}"
        )
    if not isinstance(event, dict):
        return hooks.HookResult(
            EXIT_INTERNAL_ERROR, stderr="[secret-guard] event is not an object"
        )

    if command == "pre-tool-use":
        return hooks.pre_tool_use(event)
    if command == "post-tool-use":
        return hooks.post_tool_use(event, build_scanner(environ))
    if command == "session-end":
        return hooks.session_end(event, build_scanner(environ))
    return hooks.HookResult(EXIT_INTERNAL_ERROR, stderr=USAGE)


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        sys.stderr.write(USAGE + "\n")
        return EXIT_INTERNAL_ERROR
    result = run(args[0], sys.stdin.read(), os.environ)
    if result.stdout:
        sys.stdout.write(result.stdout + "\n")
    if result.stderr:
        sys.stderr.write(result.stderr + "\n")
    return result.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
