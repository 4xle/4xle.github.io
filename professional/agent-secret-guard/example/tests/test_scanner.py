import base64
from urllib.parse import quote

import fakes
import pytest

from secret_guard.known_values import (
    KnownSecrets,
    secret_values_from_dotenv,
    secret_values_from_environ,
)
from secret_guard.patterns import RULES
from secret_guard.scanner import EXACT_RULE, Scanner


@pytest.fixture
def scanner() -> Scanner:
    return Scanner(KnownSecrets.build([]))


def test_rule_pack_has_fifteen_uniquely_named_rules() -> None:
    assert len(RULES) == 15
    assert len({r.name for r in RULES}) == 15


@pytest.mark.parametrize(
    ("token", "rule"),
    [
        (fakes.aws_access_key_id(), "aws-access-key-id"),
        (fakes.github_token(), "github-token"),
        (fakes.stripe_test_key(), "stripe-key"),
        (fakes.anthropic_key(), "anthropic-api-key"),
        (fakes.openai_style_key(), "openai-style-key"),
        (fakes.slack_webhook(), "slack-webhook-url"),
        (fakes.pem_header(), "private-key-block"),
        (fakes.jwt(), "jwt"),
    ],
)
def test_format_rules_detect_and_fully_redact(
    scanner: Scanner, token: str, rule: str
) -> None:
    redacted, findings = scanner.redact(f"output: {token} done")
    assert [f.rule for f in findings] == [rule]
    assert redacted == f"output: [REDACTED:{rule}] done"


def test_specific_rule_wins_over_broad_overlapping_rule(scanner: Scanner) -> None:
    # The anthropic key also satisfies the broader sk- rule; ordering decides.
    assert [f.rule for f in scanner.scan(fakes.anthropic_key())] == [
        "anthropic-api-key"
    ]


def test_contextual_rules_redact_only_the_secret_part(scanner: Scanner) -> None:
    text = "postgres://app_user:" + fakes.filler(12) + "@db.internal:5432/app"
    redacted, _ = scanner.redact(text)
    assert (
        redacted
        == "postgres://app_user:[REDACTED:url-credentials]@db.internal:5432/app"
    )

    header = "Authorization: Bearer " + fakes.filler(32)
    assert scanner.redact(header)[0] == "Authorization: Bearer [REDACTED:bearer-token]"


def test_uuids_and_git_shas_are_not_redacted(scanner: Scanner) -> None:
    text = "API_TOKEN_ID=123e4567-e89b-12d3-a456-426614174000 commit " + "a1b2c3d4" * 5
    assert scanner.scan(text) == []


def test_ordinary_output_is_left_alone(scanner: Scanner) -> None:
    text = "Ran 42 tests in 0.8s\nOK\nTOKEN_TTL=3600\nsk-short"
    assert scanner.redact(text) == (text, [])


def test_known_value_is_found_without_any_format(scanner: Scanner) -> None:
    password = fakes.opaque_password()
    assert scanner.scan(f"connected with {password}") == []  # shapeless to the regexes

    known = Scanner(KnownSecrets.build([password]))
    redacted, findings = known.redact(f"connected with {password}")
    assert redacted == f"connected with [REDACTED:{EXACT_RULE}]"
    assert findings[0].rule == EXACT_RULE


@pytest.mark.parametrize(
    "encode",
    [
        lambda v: quote(v, safe=""),
        lambda v: base64.b64encode(v.encode()).decode(),
    ],
    ids=["url-quoted", "base64"],
)
def test_known_value_cheap_encodings_are_found(encode) -> None:
    value = fakes.opaque_password() + "/+?"
    scanner = Scanner(KnownSecrets.build([value]))
    assert [f.rule for f in scanner.scan(f"x={encode(value)}")] == [EXACT_RULE]


def test_exact_match_takes_precedence_over_format_rule() -> None:
    token = fakes.github_token()
    findings = Scanner(KnownSecrets.build([token])).scan(token)
    assert [f.rule for f in findings] == [EXACT_RULE]


def test_short_known_values_are_ignored_to_avoid_noise() -> None:
    assert KnownSecrets.build(["8080", "true"]).values == ()


def test_environ_values_are_taken_from_secret_names_only() -> None:
    environ = {
        "API_TOKEN": "value-one-fake",
        "DB_PASSWORD": "value-two-fake",
        "HOME": "/home/someone",
        "SSH_AUTH_SOCK": "/tmp/agent.sock",
        "MONKEY_COUNT": "123456789",
    }
    assert sorted(secret_values_from_environ(environ)) == [
        "value-one-fake",
        "value-two-fake",
    ]


def test_dotenv_parsing_handles_export_quotes_and_comments(tmp_path) -> None:
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        "# comment\nexport A='quoted value 1'\nB=\"double 2\"\nC=plain3\n\nnot a pair\n",
        encoding="utf-8",
    )
    assert secret_values_from_dotenv(dotenv) == ["quoted value 1", "double 2", "plain3"]
    assert secret_values_from_dotenv(tmp_path / "missing.env") == []
