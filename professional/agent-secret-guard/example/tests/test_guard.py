import pytest

from secret_guard.guard import check_command, check_tool_call, is_secret_file


@pytest.mark.parametrize(
    ("command", "rule"),
    [
        ("echo $API_TOKEN", "print-secret-var"),
        ('echo "${DB_PASSWORD}"', "print-secret-var"),
        ("printf '%s\\n' \"$STRIPE_SECRET_KEY\"", "print-secret-var"),
        ("cd app && echo $GITHUB_TOKEN | wc -c", "print-secret-var"),
        ("printenv AWS_SECRET_ACCESS_KEY", "print-secret-var"),
        ("env", "dump-environment"),
        ("env | grep -i key", "dump-environment"),
        ("printenv | sort", "dump-environment"),
        ("export -p", "dump-environment"),
        ("declare -p API_TOKEN", "dump-environment"),
        ("set", "dump-environment"),
        ("cat .env", "read-secret-file"),
        ("cat ~/.env.local", "read-secret-file"),
        ("head -n 3 config/prod.env", "read-secret-file"),
        ("grep DATABASE /srv/app/.env.production", "read-secret-file"),
        ("less ~/.ssh/id_ed25519", "read-secret-file"),
        ("while read line; do :; done < .env", "read-secret-file"),
    ],
)
def test_blocks_common_accidental_exposures(command: str, rule: str) -> None:
    verdict = check_command(command)
    assert not verdict.allowed
    assert verdict.rule == rule
    assert verdict.reason


@pytest.mark.parametrize(
    "command",
    [
        "source .env",
        ". ./.env.local",
        "set -a && source .env && set +a && make test",
        "env FOO=1 make build",
        "env | cut -d= -f1",
        "echo $HOME $PATH",
        "echo $SSH_AUTH_SOCK",
        "echo $TOKENIZERS_PARALLELISM",
        'test -n "$API_TOKEN" && echo set',
        'curl -H "Authorization: Bearer $API_TOKEN" https://api.example.test/v1',
        "cat .env.example",
        "cat README.md | grep -i token",
        "git log --oneline -5 2>&1",
        "echo 'unbalanced",
    ],
)
def test_allows_safe_and_ordinary_commands(command: str) -> None:
    assert check_command(command).allowed, command


def test_read_tool_on_secret_file_is_blocked() -> None:
    verdict = check_tool_call("Read", {"file_path": "/work/app/.env"})
    assert verdict.rule == "read-secret-file"
    assert check_tool_call("Read", {"file_path": "/work/app/.env.sample"}).allowed


def test_unknown_tools_and_malformed_inputs_are_allowed() -> None:
    assert check_tool_call("WebSearch", {"query": "echo $API_TOKEN"}).allowed
    assert check_tool_call("Bash", {"command": None}).allowed
    assert check_tool_call("Bash", {}).allowed


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (".env", True),
        ("deploy/.env.staging", True),
        ("secrets.env", True),
        ("server.pem", True),
        ("~/.aws/credentials", True),
        (".env.template", False),
        ("environment.py", False),
        ("keys.md", False),
    ],
)
def test_secret_file_classification(path: str, expected: bool) -> None:
    assert is_secret_file(path) is expected
