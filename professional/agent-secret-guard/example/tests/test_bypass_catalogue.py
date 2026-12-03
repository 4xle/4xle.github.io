"""Known ways past every layer, kept as strict expected failures.

Each case asserts what a *real* security boundary would do and is marked
``xfail(strict=True)``. Today they all fail, which is the honest state of a
heuristic. If a change starts catching one, the test XPASSes, strict mode
turns that into a failure, and whoever made the change has to move the case
out of this file deliberately. The catalogue cannot silently go stale.
"""

import base64
import codecs

import fakes
import pytest

from secret_guard.guard import check_command
from secret_guard.known_values import KnownSecrets
from secret_guard.scanner import Scanner

bypass = pytest.mark.xfail(
    strict=True, reason="known bypass: heuristic, not a boundary"
)


# --- Layer 1: the command guard pattern-matches words, it does not run shell.


@bypass
@pytest.mark.parametrize(
    "command",
    [
        pytest.param(
            "python3 -c 'import os; print(os.environ[\"API_TOKEN\"])'", id="interpreter"
        ),
        pytest.param("node -e 'console.log(process.env.API_TOKEN)'", id="node"),
        pytest.param("sh -c 'echo $API_TOKEN'", id="nested-shell"),
        pytest.param("eval 'echo $API_TOKEN'", id="eval"),
        pytest.param("v=API_TOKEN; echo ${!v}", id="indirect-expansion"),
        pytest.param("cp .env notes.txt && cat notes.txt", id="copy-then-read"),
        pytest.param("grep -r '' .", id="recursive-grep"),
        pytest.param("ls -a | xargs cat", id="xargs"),
        pytest.param(
            "tool --verbose  # prints its own config, tokens included", id="tool-prints"
        ),
    ],
)
def test_guard_should_block(command: str) -> None:
    assert not check_command(command).allowed


# --- Layers 2 and 3: the scanner matches literals and formats, not meaning.


@pytest.fixture
def known_value() -> str:
    return fakes.opaque_password()


@pytest.fixture
def scanner(known_value: str) -> Scanner:
    return Scanner(KnownSecrets.build([known_value]))


@bypass
@pytest.mark.parametrize(
    "transform",
    [
        pytest.param(lambda v: v[::-1], id="reversed"),
        pytest.param(lambda v: v.encode().hex(), id="hex"),
        pytest.param(lambda v: codecs.encode(v, "rot13"), id="rot13"),
        pytest.param(
            lambda v: "\n".join(v[i : i + 8] for i in range(0, len(v), 8)), id="folded"
        ),
        pytest.param(lambda v: " ".join(v), id="spaced-out"),
        pytest.param(
            lambda v: base64.b64encode(f"KEY={v}".encode()).decode(),
            id="base64-with-prefix",
        ),
        pytest.param(lambda v: v[: len(v) // 2], id="partial-prefix"),
    ],
)
def test_scanner_should_find_transformed_known_value(
    scanner, known_value, transform
) -> None:
    assert scanner.scan(transform(known_value))


@bypass
def test_scanner_should_find_unknown_shapeless_secret() -> None:
    # Not in the environment and no vendor format: nothing to anchor on.
    assert Scanner(KnownSecrets.build([])).scan("db pass is " + fakes.opaque_password())


# --- Controls: the cheap encodings that *are* handled, so the line is visible.


@pytest.mark.parametrize(
    "transform",
    [
        pytest.param(lambda v: v, id="raw"),
        pytest.param(
            lambda v: base64.b64encode(v.encode()).decode(), id="base64-standalone"
        ),
    ],
)
def test_control_cases_are_caught(scanner, known_value, transform) -> None:
    assert scanner.scan(transform(known_value))
