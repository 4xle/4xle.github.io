"""Configuration: defaults, JSON loading and strict validation.

A config file is plain JSON so the package needs no third-party parser and runs on
Python 3.10 (``tomllib`` only arrived in 3.11). Unknown keys are errors, not
warnings: a typo in ``"ignroe"`` should not silently disable nothing.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pystandards.models import Severity

CONFIG_FILENAME = ".pystandards.json"

# Test code is deliberately excluded by default. Tests assert heavily, build bad inputs on
# purpose and use dynamic helpers, so the rules would mostly produce noise there.
DEFAULT_EXCLUDE: tuple[str, ...] = ("**/test_*.py", "**/tests/**", "**/conftest.py")

_TOP_LEVEL_KEYS = {"select", "ignore", "exclude", "fail_on", "options"}

# option name -> minimum allowed value
_INT_OPTIONS = {
    "max_function_lines": 1,
    "min_assertions": 0,
    "assertion_min_statements": 0,
    "try_max_body_statements": 1,
    "if_chain_min_branches": 2,
}


class ConfigError(Exception):
    """Raised for a config file or command-line selection the tool cannot honour."""


@dataclass(frozen=True, slots=True)
class Config:
    """Everything a rule or the analyser may consult. Immutable once built."""

    select: frozenset[str] | None = None  # None means "every rule"
    ignore: frozenset[str] = frozenset()
    exclude: tuple[str, ...] = DEFAULT_EXCLUDE
    fail_on: Severity = Severity.WARNING
    max_function_lines: int = 60
    min_assertions: int = 2
    assertion_min_statements: int = 4
    try_max_body_statements: int = 3
    if_chain_min_branches: int = 3


def _string_list(value: Any, key: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ConfigError(f"'{key}' must be a list of strings")
    return value


def check_codes(codes: list[str], known: frozenset[str], key: str) -> frozenset[str]:
    """Reject rule codes the registry does not know."""
    unknown = sorted(set(codes) - known)
    if unknown:
        raise ConfigError(f"unknown rule code(s) in {key}: {', '.join(unknown)}")
    return frozenset(codes)


def _parse_fail_on(value: Any) -> Severity:
    if value not in {s.value for s in Severity}:
        raise ConfigError("'fail_on' must be 'warning' or 'error'")
    return Severity(value)


def _parse_options(raw: Any) -> dict[str, int]:
    if not isinstance(raw, dict):
        raise ConfigError("'options' must be an object")
    unknown = sorted(set(raw) - set(_INT_OPTIONS))
    if unknown:
        raise ConfigError(f"unknown option(s): {', '.join(unknown)}")
    for name, value in raw.items():
        if isinstance(value, bool) or not isinstance(value, int):
            raise ConfigError(f"option '{name}' must be an integer")
        if value < _INT_OPTIONS[name]:
            raise ConfigError(f"option '{name}' must be at least {_INT_OPTIONS[name]}")
    return dict(raw)


def config_from_dict(data: Any, known_codes: frozenset[str]) -> Config:
    """Build a validated :class:`Config` from decoded JSON."""
    if not isinstance(data, dict):
        raise ConfigError("the config file must contain a JSON object")
    unknown = sorted(set(data) - _TOP_LEVEL_KEYS)
    if unknown:
        raise ConfigError(f"unknown config key(s): {', '.join(unknown)}")

    values: dict[str, Any] = {}
    if "select" in data:
        values["select"] = check_codes(
            _string_list(data["select"], "select"), known_codes, "'select'"
        )
    if "ignore" in data:
        values["ignore"] = check_codes(
            _string_list(data["ignore"], "ignore"), known_codes, "'ignore'"
        )
    if "exclude" in data:
        values["exclude"] = tuple(_string_list(data["exclude"], "exclude"))
    if "fail_on" in data:
        values["fail_on"] = _parse_fail_on(data["fail_on"])
    if "options" in data:
        values.update(_parse_options(data["options"]))
    return Config(**values)


def load_config(path: Path | None, search_dir: Path, known_codes: frozenset[str]) -> Config:
    """Load ``path`` if given, else ``search_dir/.pystandards.json`` if it exists, else defaults."""
    chosen = path
    if chosen is None:
        candidate = search_dir / CONFIG_FILENAME
        if not candidate.is_file():
            return Config()
        chosen = candidate
    if not chosen.is_file():
        raise ConfigError(f"config file not found: {chosen}")
    try:
        data = json.loads(chosen.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ConfigError(f"cannot read config {chosen}: {exc}") from exc
    return config_from_dict(data, known_codes)
