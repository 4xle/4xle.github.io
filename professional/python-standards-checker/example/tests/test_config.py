"""Config parsing and validation."""

import json

import pytest

from pystandards.config import (
    CONFIG_FILENAME,
    DEFAULT_EXCLUDE,
    Config,
    ConfigError,
    config_from_dict,
    load_config,
)
from pystandards.models import Severity
from pystandards.registry import known_codes

CODES = known_codes()


def build(data):
    return config_from_dict(data, CODES)


def test_defaults():
    config = Config()
    assert config.select is None
    assert config.ignore == frozenset()
    assert config.exclude == DEFAULT_EXCLUDE
    assert config.fail_on is Severity.WARNING
    assert (config.max_function_lines, config.min_assertions) == (60, 2)


def test_empty_object_gives_defaults():
    assert build({}) == Config()


def test_full_config():
    config = build(
        {
            "select": ["fn-length", "os-path"],
            "ignore": ["os-path"],
            "exclude": ["gen/**"],
            "fail_on": "error",
            "options": {"max_function_lines": 40, "min_assertions": 0},
        }
    )
    assert config.select == frozenset({"fn-length", "os-path"})
    assert config.ignore == frozenset({"os-path"})
    assert config.exclude == ("gen/**",)
    assert config.fail_on is Severity.ERROR
    assert config.max_function_lines == 40
    assert config.min_assertions == 0


def test_config_is_frozen():
    with pytest.raises(AttributeError):
        Config().max_function_lines = 1  # type: ignore[misc]


@pytest.mark.parametrize(
    ("data", "fragment"),
    [
        ([], "JSON object"),
        ({"ignroe": []}, "unknown config key"),
        ({"select": ["nope"]}, "unknown rule code"),
        ({"ignore": ["nope", "also-nope"]}, "also-nope, nope"),
        ({"select": "fn-length"}, "list of strings"),
        ({"ignore": [1]}, "list of strings"),
        ({"exclude": "x"}, "list of strings"),
        ({"fail_on": "fatal"}, "'warning' or 'error'"),
        ({"fail_on": 3}, "'warning' or 'error'"),
        ({"options": []}, "must be an object"),
        ({"options": {"bogus": 1}}, "unknown option"),
        ({"options": {"max_function_lines": "60"}}, "integer"),
        ({"options": {"max_function_lines": True}}, "integer"),
        ({"options": {"max_function_lines": 0}}, "at least 1"),
        ({"options": {"min_assertions": -1}}, "at least 0"),
        ({"options": {"if_chain_min_branches": 1}}, "at least 2"),
    ],
)
def test_invalid_configs_are_rejected(data, fragment):
    with pytest.raises(ConfigError, match=fragment):
        build(data)


def test_load_missing_explicit_path(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "nope.json", tmp_path, CODES)


def test_load_invalid_json(tmp_path):
    path = tmp_path / "c.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ConfigError, match="cannot read config"):
        load_config(path, tmp_path, CODES)


def test_load_undecodable_file(tmp_path):
    path = tmp_path / "c.json"
    path.write_bytes(b"\xff\xfe")
    with pytest.raises(ConfigError):
        load_config(path, tmp_path, CODES)


def test_autodiscovery_from_search_dir(tmp_path):
    (tmp_path / CONFIG_FILENAME).write_text(json.dumps({"fail_on": "error"}), encoding="utf-8")
    assert load_config(None, tmp_path, CODES).fail_on is Severity.ERROR


def test_no_file_means_defaults(tmp_path):
    assert load_config(None, tmp_path, CODES) == Config()


def test_explicit_path_beats_autodiscovery(tmp_path):
    (tmp_path / CONFIG_FILENAME).write_text(json.dumps({"fail_on": "error"}), encoding="utf-8")
    other = tmp_path / "other.json"
    other.write_text(json.dumps({"ignore": ["os-path"]}), encoding="utf-8")
    config = load_config(other, tmp_path, CODES)
    assert config.fail_on is Severity.WARNING
    assert config.ignore == frozenset({"os-path"})
