from pathlib import Path

from docgraph.state import WorkStore
from docgraph.text import content_hash, naive_content_hash, split_sections, strip_nul


def test_hash_ignores_nul_bytes() -> None:
    assert content_hash("ab\x00c\x00") == content_hash("abc")


def test_naive_hash_is_the_bug() -> None:
    assert naive_content_hash("ab\x00c") != naive_content_hash("abc")


def test_hash_before_clean_disagrees_with_stored_text(tmp_path: Path) -> None:
    raw = "alpha\x00 beta"
    store = WorkStore(tmp_path / "w.db")
    cleaned = strip_nul(raw)
    store.put_doc("good", "p", content_hash(raw), 1, cleaned, [cleaned])
    store.put_doc("bad", "p", naive_content_hash(raw), 1, cleaned, [cleaned])
    assert store.verify_hashes() == ["bad"]


def test_split_sections_keeps_original_whitespace() -> None:
    parts = split_sections("one  two\nthree\n\n\n   \nfour")
    assert parts == ["one  two\nthree", "four"]
