"""Text hygiene. The order of these steps is load-bearing.

NUL bytes are removed *first*. Everything downstream (hash, dedup, span offsets,
database insert) must see the same string, so there is exactly one cleaning point.
"""

import hashlib
import re
import unicodedata

NUL = "\x00"
_WS = re.compile(r"\s+")


def strip_nul(text: str) -> str:
    return text.replace(NUL, "")


def collapse_ws(text: str) -> str:
    return _WS.sub(" ", text).strip()


def normalise_for_match(text: str) -> str:
    """Folded form used for embeddings: NFKC, collapsed whitespace, case-folded."""
    return collapse_ws(unicodedata.normalize("NFKC", text)).casefold()


def content_hash(text: str) -> str:
    """Exact-dedup hash: SHA-256 of the NUL-stripped text, byte for byte otherwise."""
    return hashlib.sha256(strip_nul(text).encode("utf-8")).hexdigest()


def naive_content_hash(text: str) -> str:
    """The bug, kept for tests: hashing before cleaning."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def split_sections(text: str) -> list[str]:
    """Sections are blank-line separated blocks; original whitespace is preserved."""
    parts = re.split(r"\n[ \t]*\n", text)
    return [p for p in parts if p.strip()]
