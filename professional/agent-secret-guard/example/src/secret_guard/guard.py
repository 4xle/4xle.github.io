"""Layer one: refuse tool calls that are likely to print a secret.

It targets the everyday, unintentional commands an agent issues when it
wants to "check the key is set": ``echo $API_TOKEN``, ``printenv``,
``cat .env``. It parses just enough shell to avoid false alarms on the
obvious safe forms (``source .env``, ``env FOO=1 make``). It is not a shell
parser and it is not a sandbox; see ``tests/test_bypass_catalogue.py``.
"""

import re
import shlex
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath

from secret_guard.names import is_secret_name

# Commands whose job is to show file contents.
READERS = frozenset(
    {
        "cat",
        "tac",
        "less",
        "more",
        "head",
        "tail",
        "bat",
        "nl",
        "strings",
        "xxd",
        "od",
        "hexdump",
        "base64",
        "sed",
        "awk",
        "grep",
        "rg",
        "cut",
        "sort",
        "uniq",
        "diff",
    }
)
PRINTERS = frozenset({"echo", "printf"})
DUMPERS = frozenset({"env", "printenv", "set", "export", "declare"})

_TEMPLATE_SUFFIXES = (".example", ".sample", ".template", ".dist")
_SECRET_FILE_NAMES = frozenset(
    {
        ".netrc",
        ".pgpass",
        "credentials",
        "id_rsa",
        "id_ecdsa",
        "id_ed25519",
        ".npmrc",
        ".pypirc",
    }
)
_VAR_REF = re.compile(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)")
_SEGMENT_SPLIT = re.compile(r"\|\||&&|[|;&\n]")
_INPUT_REDIRECT = re.compile(r"<\s*([^\s<>|;&]+)")


@dataclass(frozen=True, slots=True)
class Verdict:
    allowed: bool
    rule: str = ""
    reason: str = ""


ALLOW = Verdict(allowed=True)


def is_secret_file(path: str) -> bool:
    name = PurePosixPath(path.strip("'\"")).name
    if name.endswith(_TEMPLATE_SUFFIXES):
        return False
    if name == ".env" or name.startswith(".env.") or name.endswith(".env"):
        return True
    return name in _SECRET_FILE_NAMES or name.endswith((".pem", ".key", ".p12", ".pfx"))


def _split_words(segment: str) -> list[str]:
    """shlex words, degrading to a whitespace split on unbalanced quoting.

    The segment splitter cuts on `|` and `;` even inside quotes, so a valid
    command can arrive here as an unparseable fragment. shlex has no
    non-raising mode, hence the narrow except at this library boundary.
    """
    try:
        return shlex.split(segment, comments=False, posix=True)
    except ValueError:
        return segment.split()


def _check_segment(segment: str) -> Verdict:
    words = _split_words(segment)
    if not words:
        return ALLOW
    command, args = PurePosixPath(words[0]).name, words[1:]
    positional = [a for a in args if not a.startswith("-")]

    if command in PRINTERS:
        for arg in args:
            for name in _VAR_REF.findall(arg):
                if is_secret_name(name):
                    return Verdict(
                        False,
                        "print-secret-var",
                        f"`{command} ${name}` would print a secret. "
                        f'Check it is set with `test -n "${name}"` instead.',
                    )

    if command in DUMPERS:
        # `set -a` is an option toggle, so bare `set` means no args at all.
        dumps_all = not args if command == "set" else not positional
        if command in {"env", "printenv", "set"} and dumps_all:
            return Verdict(
                False,
                "dump-environment",
                f"`{command}` with no arguments prints every variable, secrets included. "
                "List names only, e.g. `env | cut -d= -f1`.",
            )
        if command == "printenv" and any(is_secret_name(a) for a in positional):
            return Verdict(
                False, "print-secret-var", "`printenv <SECRET>` would print the value."
            )
        if command in {"export", "declare"} and "-p" in args:
            return Verdict(False, "dump-environment", f"`{command} -p` prints values.")

    if command in READERS and any(is_secret_file(a) for a in positional):
        return Verdict(
            False,
            "read-secret-file",
            f"`{command}` on a secrets file would put every value in the transcript.",
        )

    for target in _INPUT_REDIRECT.findall(segment):
        if is_secret_file(target):
            return Verdict(
                False, "read-secret-file", "Redirecting a secrets file into a command."
            )

    return ALLOW


def _is_names_only_listing(command: str) -> bool:
    """`env | cut -d= -f1` and friends strip values before anything is printed."""
    return bool(
        re.fullmatch(
            r"\s*(?:env|printenv)\s*\|\s*(?:cut\s+-d\s*=?\S*\s+-f\s*1|sed\s+.*s/=\.\*//.*)\s*",
            command,
        )
    )


def check_command(command: str) -> Verdict:
    if _is_names_only_listing(command):
        return ALLOW
    for segment in _SEGMENT_SPLIT.split(command):
        verdict = _check_segment(segment.strip())
        if not verdict.allowed:
            return verdict
    return ALLOW


def check_tool_call(tool_name: str, tool_input: Mapping[str, object]) -> Verdict:
    if tool_name == "Bash":
        command = tool_input.get("command")
        return check_command(command) if isinstance(command, str) else ALLOW
    if tool_name == "Read":
        path = tool_input.get("file_path")
        if isinstance(path, str) and is_secret_file(path):
            return Verdict(
                False,
                "read-secret-file",
                "Reading a secrets file would put every value in the transcript.",
            )
    return ALLOW
