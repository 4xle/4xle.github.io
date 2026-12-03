"""The store and registry treat files on disk as untrusted too."""

import pytest
from conftest import DASH_PARSER, block

from citeheal.contract import extract_fence, validate_entries
from citeheal.parsers import BracketParser
from citeheal.registry import ParserRegistry
from citeheal.sandbox import SubprocessSandbox
from citeheal.store import ParserStore


@pytest.mark.parametrize("bad", ["../evil", "a/b", "", "UPPER", ".hidden", "x" * 65, "a.py"])
def test_store_rejects_unsafe_source_ids(tmp_path, bad):
    store = ParserStore(tmp_path)
    with pytest.raises(ValueError):
        store.save(bad, "NAME = 'x'")
    assert store.load(bad) is None
    assert list(tmp_path.iterdir()) == []


def test_store_roundtrip_is_utf8(tmp_path):
    store = ParserStore(tmp_path / "nested")
    store.save("src-1", "NAME = 'café'")
    assert store.load("src-1") == "NAME = 'café'"
    assert store.load("other") is None


def registry(tmp_path):
    return ParserRegistry([BracketParser()], ParserStore(tmp_path), SubprocessSandbox(timeout=2.0))


def test_builtin_wins_and_needs_no_store(tmp_path):
    result = registry(tmp_path).parse("alpha", block("alpha_1"))
    assert result is not None and result.parser == "bracket"


def test_unknown_format_returns_none_so_healing_can_start(tmp_path):
    assert registry(tmp_path).parse("beta", block("beta_1")) is None


def test_persisted_parser_is_used_and_labelled(tmp_path):
    reg = registry(tmp_path)
    reg.store.save("beta", extract_fence(DASH_PARSER))
    result = reg.parse("beta", block("beta_2"))
    assert result is not None and result.parser == "generated:beta"
    assert {e.key for e in result.entries} == {"M-4", "M-5", "M-6", "M-7"}


def test_tampered_store_file_is_screened_and_not_run(tmp_path):
    reg = registry(tmp_path)
    marker = tmp_path / "pwned"
    evil = f'import os\nos.mkdir({str(marker)!r})\nNAME = "x"\ndef parse(block):\n    return []\n'
    reg.store.save("beta", evil)
    assert reg.parse("beta", block("beta_1")) is None
    assert not marker.exists()


def test_persisted_parser_that_stops_fitting_is_not_used(tmp_path):
    reg = registry(tmp_path)
    reg.store.save("beta", extract_fence(DASH_PARSER))
    assert reg.parse("beta", block("gamma_1")) is None  # format drift: back to healing


def test_validate_rejects_bad_shapes():
    text = "h\nline one\n"
    assert validate_entries(text, "nope")[1]
    assert validate_entries(text, [1])[1]
    assert validate_entries(text, [{"line": "line one"}])[1]
    assert validate_entries(text, [{"line": "line one", "key": "", "title": "t", "url": ""}])[1]
    assert validate_entries(text, [{"line": "line one", "key": "k", "title": "t", "url": ""}])[1]
    ok = [{"line": "line one", "key": "one", "title": "line", "url": ""}]
    assert validate_entries(text, ok)[1] is None


def test_extract_fence_variants():
    assert extract_fence("```python\nx = 1\n```") == "x = 1\n"
    assert extract_fence("  bare  ") == "bare"
    assert extract_fence("```python\nnever closed") is None
    assert extract_fence("   ") is None
