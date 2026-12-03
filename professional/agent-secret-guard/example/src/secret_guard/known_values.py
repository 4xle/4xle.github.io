"""Exact-value matching against secrets the session is known to hold.

Format rules only find secrets with a recognisable shape. A database password
or an internal service key has none, so the second strategy is to take the
*values* of secret-named environment variables (and, optionally, dotenv files)
and search for them literally, together with two cheap encodings an agent
commonly produces by accident: URL-quoting and standalone base64.
"""

import base64
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from secret_guard.names import is_secret_name

# Shorter values ("true", "8080", "us-east") collide with ordinary output.
MIN_VALUE_LENGTH = 8


@dataclass(frozen=True, slots=True)
class KnownSecrets:
    """Literal strings to redact wherever they appear, longest first."""

    values: tuple[str, ...]

    @classmethod
    def build(cls, raw_values: Iterable[str]) -> "KnownSecrets":
        variants: set[str] = set()
        for value in raw_values:
            match len(value):
                case length if length < MIN_VALUE_LENGTH:
                    continue
                case _:
                    variants.add(value)
                    variants.add(quote(value, safe=""))
                    variants.add(base64.b64encode(value.encode()).decode().rstrip("="))
        return cls(values=tuple(sorted(variants, key=len, reverse=True)))

    def pattern(self) -> re.Pattern[str] | None:
        """One alternation of every variant; ``None`` when nothing is known."""
        if not self.values:
            return None
        return re.compile("|".join(re.escape(v) for v in self.values))


def secret_values_from_environ(environ: Mapping[str, str]) -> list[str]:
    return [value for name, value in environ.items() if is_secret_name(name)]


def secret_values_from_dotenv(path: Path) -> list[str]:
    """Every value in a dotenv file, regardless of name: the file is secret by intent."""
    if not path.is_file():
        return []
    values: list[str] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        line = line.removeprefix("export ").strip()
        value = line.partition("=")[2].strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values.append(value)
    return values
