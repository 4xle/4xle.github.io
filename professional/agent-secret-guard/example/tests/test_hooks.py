"""Handler logic in-process, then the real wiring end to end in a subprocess.

The subprocess tests exist because unit tests of the handlers say nothing
about whether the runtime can actually *run* the hook: a wrong entry point,
a missing executable bit or stray stdout breaks the hook while every unit
test stays green.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import fakes

from secret_guard import cli, hooks
from secret_guard.known_values import KnownSecrets
from secret_guard.scanner import Scanner

EXAMPLE_ROOT = Path(__file__).resolve().parents[1]


def _bash(command: str) -> dict[str, object]:
    return {"tool_name": "Bash", "tool_input": {"command": command}}


def test_pre_tool_use_blocks_with_exit_2_and_reason_on_stderr() -> None:
    result = hooks.pre_tool_use(_bash("echo $API_TOKEN"))
    assert result.exit_code == hooks.EXIT_BLOCK
    assert result.stderr.startswith("[secret-guard:print-secret-var]")
    assert result.stdout == ""


def test_pre_tool_use_allows_silently() -> None:
    assert hooks.pre_tool_use(_bash("ls -la")) == hooks.HookResult()


def test_post_tool_use_warns_without_ever_echoing_the_value() -> None:
    password = fakes.opaque_password()
    token = fakes.github_token()
    event = {
        "tool_name": "Bash",
        "tool_input": {"command": "./show-config"},
        "tool_response": {"stdout": f"db={password}\ngh={token}", "stderr": ""},
    }
    result = hooks.post_tool_use(event, Scanner(KnownSecrets.build([password])))
    payload = json.loads(result.stdout)
    context = payload["hookSpecificOutput"]["additionalContext"]
    assert "known-value x1" in context and "github-token x1" in context
    assert password not in result.stdout and token not in result.stdout


def test_post_tool_use_is_silent_for_clean_output_and_skipped_tools() -> None:
    scanner = Scanner(KnownSecrets.build([]))
    clean = {"tool_name": "Bash", "tool_input": {}, "tool_response": "ok"}
    assert hooks.post_tool_use(clean, scanner) == hooks.HookResult()
    listing = {"tool_name": "Glob", "tool_response": [fakes.github_token()]}
    assert hooks.post_tool_use(listing, scanner) == hooks.HookResult()


def test_cli_fails_open_on_malformed_event() -> None:
    result = cli.run("pre-tool-use", "{not json", environ={})
    assert result.exit_code == cli.EXIT_INTERNAL_ERROR  # non-blocking, never 2
    assert (
        cli.run("pre-tool-use", "[]", environ={}).exit_code == cli.EXIT_INTERNAL_ERROR
    )
    assert cli.run("bogus", "{}", environ={}).exit_code == cli.EXIT_INTERNAL_ERROR


def test_build_scanner_reads_environ_and_dotenv(tmp_path) -> None:
    dotenv = tmp_path / "local.env"
    dotenv.write_text("SERVICE_URL=from-dotenv-fake-1\n", encoding="utf-8")
    scanner = cli.build_scanner(
        {"API_TOKEN": "from-environ-fake", cli.DOTENV_VAR: str(dotenv)}
    )
    assert len(scanner.scan("from-environ-fake and from-dotenv-fake-1")) == 2


# --- end to end, exactly as the agent runtime would invoke the hook ---------


def _invoke(
    command: str, event: object, extra_env: dict[str, str]
) -> subprocess.CompletedProcess:
    env = {
        "PATH": os.environ["PATH"],
        "PYTHONPATH": str(EXAMPLE_ROOT / "src"),
        **extra_env,
    }
    return subprocess.run(
        [sys.executable, "-m", "secret_guard", command],
        input=json.dumps(event),
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=False,
    )


def test_subprocess_pre_tool_use_blocks() -> None:
    proc = _invoke("pre-tool-use", _bash("cat .env"), {})
    assert proc.returncode == 2
    assert "read-secret-file" in proc.stderr
    assert proc.stdout == ""


def test_subprocess_post_tool_use_uses_the_inherited_environment() -> None:
    value = fakes.opaque_password()
    event = {"tool_name": "Bash", "tool_input": {}, "tool_response": f"value: {value}"}
    proc = _invoke("post-tool-use", event, {"DB_PASSWORD": value})
    assert proc.returncode == 0
    assert (
        "known-value"
        in json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]
    )
    assert value not in proc.stdout + proc.stderr


def test_subprocess_session_end_scrubs_the_transcript(tmp_path) -> None:
    transcript = tmp_path / "session.jsonl"
    transcript.write_text(
        json.dumps({"text": fakes.anthropic_key()}) + "\n", encoding="utf-8"
    )
    proc = _invoke("session-end", {"transcript_path": str(transcript)}, {})
    assert proc.returncode == 0
    assert "scrubbed 1/1" in proc.stderr
    assert "[REDACTED:anthropic-api-key]" in transcript.read_text(encoding="utf-8")
