"""The checker run over its own source.

The first run of the default rule set over this package flagged only the ``assertions``
rule (the blunt "minimum N asserts" proxy). The project's own ``.pystandards.json``
ignores that one rule rather than padding functions with vacuous asserts; every other
rule must stay clean.
"""

from pathlib import Path

from pystandards.analyzer import analyse_paths
from pystandards.config import CONFIG_FILENAME, Config, load_config
from pystandards.registry import known_codes

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"


def test_own_source_is_clean_under_the_project_config():
    config = load_config(ROOT / CONFIG_FILENAME, ROOT, known_codes())
    report = analyse_paths([SRC], config)
    assert report.errors == []
    assert len(report.files) >= 20
    assert [f"{v.rule}:{v.path.name}:{v.line}" for v in report.violations] == []


def test_only_the_assertion_proxy_fires_on_default_settings():
    report = analyse_paths([SRC], Config())
    assert report.errors == []
    assert set(report.count_by_rule()) == {"assertions"}


def test_project_config_ignores_exactly_the_assertion_rule():
    config = load_config(ROOT / CONFIG_FILENAME, ROOT, known_codes())
    assert config.ignore == frozenset({"assertions"})
    assert config.select is None
