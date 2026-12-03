"""Decide whether an environment variable *name* suggests a secret value."""

SECRET_WORDS = frozenset(
    {
        "KEY",
        "APIKEY",
        "TOKEN",
        "SECRET",
        "PASSWORD",
        "PASSWD",
        "PASS",
        "CREDENTIAL",
        "CREDENTIALS",
        "AUTH",
        "PRIVATE",
    }
)

# Names that contain a secret word but are known to hold harmless values.
NOT_SECRET = frozenset({"SSH_AUTH_SOCK", "TOKENIZERS_PARALLELISM", "GPG_TTY"})


def is_secret_name(name: str) -> bool:
    """True when an underscore-separated part of ``name`` is a secret word.

    Matching whole parts (not substrings) keeps ``MONKEY_COUNT`` and
    ``KEYBOARD_LAYOUT`` out, at the cost of missing ``MYAPIKEYVALUE``-style
    run-together names.
    """
    upper = name.upper()
    if upper in NOT_SECRET:
        return False
    return any(part in SECRET_WORDS for part in upper.split("_"))
