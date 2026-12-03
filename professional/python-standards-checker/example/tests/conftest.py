"""Shared helpers: run one rule over a snippet or a fixture file."""

import textwrap
from pathlib import Path

import pytest

from pystandards.analyzer import analyse_source
from pystandards.config import Config
from pystandards.models import Violation
from pystandards.registry import all_rules

FIXTURES = Path(__file__).parent / "fixtures"


def run_rule(code: str, source: str, **overrides: object) -> list[Violation]:
    """Run exactly one rule over ``source`` (dedented) and return its violations."""
    rules = [r for r in all_rules() if r.code == code]
    assert len(rules) == 1, f"unknown rule {code}"
    config = Config(**overrides)  # type: ignore[arg-type]
    report = analyse_source(textwrap.dedent(source), Path("mod.py"), config, rules)
    assert report.error is None, report.error
    return report.violations


def run_fixture(code: str, name: str, **overrides: object) -> list[Violation]:
    source = (FIXTURES / f"{name}.py").read_text(encoding="utf-8")
    return run_rule(code, source, **overrides)


@pytest.fixture
def write_tree(tmp_path: Path):
    """Return a function that writes ``{relative path: text}`` under tmp_path."""

    def _write(files: dict[str, str]) -> Path:
        for rel, text in files.items():
            target = tmp_path / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        return tmp_path

    return _write
