"""A compliant module: expects 0 violations under the default config."""

from abc import ABC, abstractmethod
from pathlib import Path


class Store(ABC):
    @abstractmethod
    def load(self, key: str) -> str: ...


def read_config(path: Path) -> dict[str, str]:
    assert path.suffix == ".txt"
    pairs: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        key, _, value = line.partition("=")
        pairs[key.strip()] = value.strip()
    assert isinstance(pairs, dict)
    return pairs


def describe(cmd: str) -> str:
    assert isinstance(cmd, str)
    assert cmd == cmd.strip()
    match cmd:
        case "start":
            return "starting"
        case "stop":
            return "stopping"
        case "restart" | "reload":
            return "cycling"
        case _:
            return "unknown"


def lookup(table: dict[str, int], key: str) -> int:
    if key in table:
        return table[key]
    return 0
