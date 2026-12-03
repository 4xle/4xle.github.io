"""Per-subprocess environments, so one provider's credentials never reach another's process.

Many LLM SDKs run the model loop in a child process and read credentials from
well-known environment variable names. If the gateway sets those names on its
own process (os.environ) to switch provider, every concurrent request and every
later child inherits them. Instead, each child gets an environment built from
an allowlist plus exactly one provider's credentials, mapped onto the names that
child expects. The parent's os.environ is never mutated.
"""

from collections.abc import Mapping
from dataclasses import dataclass

# Variables a child needs to run at all. Everything else is dropped by default.
DEFAULT_PASSTHROUGH: frozenset[str] = frozenset(
    {"PATH", "HOME", "LANG", "LC_ALL", "TZ", "TMPDIR"}
)


@dataclass(frozen=True)
class ProviderCredentials:
    """Where a provider's secrets live in the parent and what the child calls them."""

    provider: str
    # child variable name -> parent variable name, e.g. {"LLM_API_KEY": "PROVIDER_A_KEY"}
    secret_sources: Mapping[str, str]
    # non-secret settings set verbatim in the child, e.g. {"LLM_BACKEND": "provider-a"}
    settings: Mapping[str, str]


class MissingCredential(Exception):
    pass


class CredentialLeak(Exception):
    pass


def build_child_env(
    parent_env: Mapping[str, str],
    credentials: ProviderCredentials,
    passthrough: frozenset[str],
) -> dict[str, str]:
    missing = [
        src for src in credentials.secret_sources.values() if not parent_env.get(src)
    ]
    if missing:
        raise MissingCredential(
            f"{credentials.provider}: parent is missing {sorted(missing)}"
        )

    env = {name: parent_env[name] for name in passthrough if name in parent_env}
    env.update(credentials.settings)
    for child_name, parent_name in credentials.secret_sources.items():
        env[child_name] = parent_env[parent_name]
    return env


def assert_isolated(
    env: Mapping[str, str],
    parent_env: Mapping[str, str],
    others: list[ProviderCredentials],
) -> None:
    """Fail closed if any other provider's secret *value* appears anywhere in env.

    Checking values rather than names catches the case where a secret was copied
    under an innocent-looking name.
    """
    for other in others:
        for parent_name in other.secret_sources.values():
            secret = parent_env.get(parent_name)
            if secret and secret in env.values():
                raise CredentialLeak(
                    f"a credential belonging to {other.provider} is present"
                )
