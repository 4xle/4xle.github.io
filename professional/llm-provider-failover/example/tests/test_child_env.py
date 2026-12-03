import json
import os
import subprocess
import sys

import pytest

from failover_gateway.child_env import (
    DEFAULT_PASSTHROUGH,
    CredentialLeak,
    MissingCredential,
    ProviderCredentials,
    assert_isolated,
    build_child_env,
)

# Synthetic values only; nothing here is a real credential.
PARENT_ENV = {
    "PATH": "/usr/bin:/bin",
    "HOME": "/home/worker",
    "PROVIDER_A_KEY": "fake-key-aaaa",
    "PROVIDER_B_KEY": "fake-key-bbbb",
    "QUEUE_ACCESS_KEY": "fake-queue-key",
}

PROVIDER_A = ProviderCredentials(
    provider="provider-a",
    secret_sources={"LLM_API_KEY": "PROVIDER_A_KEY"},
    settings={"LLM_BACKEND": "provider-a"},
)
PROVIDER_B = ProviderCredentials(
    provider="provider-b",
    secret_sources={"LLM_API_KEY": "PROVIDER_B_KEY"},
    settings={"LLM_BACKEND": "provider-b", "LLM_REGION": "region-1"},
)


def test_child_gets_only_its_own_key_under_the_generic_name() -> None:
    env = build_child_env(PARENT_ENV, PROVIDER_B, DEFAULT_PASSTHROUGH)
    assert env["LLM_API_KEY"] == "fake-key-bbbb"
    assert env["LLM_BACKEND"] == "provider-b"
    assert "PROVIDER_A_KEY" not in env
    assert "PROVIDER_B_KEY" not in env  # the parent's naming does not leak either


def test_unrelated_parent_secrets_are_dropped_by_default() -> None:
    env = build_child_env(PARENT_ENV, PROVIDER_A, DEFAULT_PASSTHROUGH)
    assert "QUEUE_ACCESS_KEY" not in env
    assert env["PATH"] == "/usr/bin:/bin"


def test_building_a_child_env_never_mutates_the_parent() -> None:
    parent = dict(PARENT_ENV)
    build_child_env(parent, PROVIDER_B, DEFAULT_PASSTHROUGH)
    assert parent == PARENT_ENV


def test_missing_credential_fails_at_build_time() -> None:
    parent = {k: v for k, v in PARENT_ENV.items() if k != "PROVIDER_B_KEY"}
    with pytest.raises(MissingCredential):
        build_child_env(parent, PROVIDER_B, DEFAULT_PASSTHROUGH)


def test_isolation_check_passes_for_a_clean_env() -> None:
    env = build_child_env(PARENT_ENV, PROVIDER_A, DEFAULT_PASSTHROUGH)
    assert_isolated(env, PARENT_ENV, [PROVIDER_B])


def test_isolation_check_catches_a_secret_copied_under_another_name() -> None:
    env = build_child_env(PARENT_ENV, PROVIDER_A, DEFAULT_PASSTHROUGH)
    env["DEBUG_NOTE"] = PARENT_ENV["PROVIDER_B_KEY"]
    with pytest.raises(CredentialLeak):
        assert_isolated(env, PARENT_ENV, [PROVIDER_B])


def test_a_real_subprocess_sees_only_the_isolated_environment() -> None:
    parent = {**PARENT_ENV, "PATH": os.environ.get("PATH", "")}
    env = build_child_env(parent, PROVIDER_A, DEFAULT_PASSTHROUGH)
    probe = "import json, os; print(json.dumps(dict(os.environ)))"
    completed = subprocess.run(
        [sys.executable, "-c", probe],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    seen = json.loads(completed.stdout)
    assert seen["LLM_API_KEY"] == "fake-key-aaaa"
    assert "fake-key-bbbb" not in seen.values()
    assert "PROVIDER_B_KEY" not in seen
