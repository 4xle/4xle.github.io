"""The ingest endpoint, minus HTTP: signed requests, PII filter, vocabulary, atomic replace.

Order inside ``handle`` is deliberate:

1. authenticate (HMAC over ``timestamp.body``), before anything is parsed;
2. validate shape;
3. normalise;
4. PII filter, *before* the vocabulary check, so a quarantined value can never be what
   adds a new term to the vocabulary;
5. vocabulary check, with open-vocabulary additions made under a lock;
6. one transaction that replaces the document's rows.
"""

import hashlib
import hmac
import json
import re
import sqlite3
import threading
import time
import unicodedata
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from docgraph.text import NUL, collapse_ws

SEED_VOCABULARY = ("supplies", "owns", "audits", "licenses", "partners with")

# Toy patterns for the example. A real filter is a separate, maintained component.
_PII = (
    ("email", re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")),
    ("phone", re.compile(r"\b\d{3}[- ]\d{4}\b")),
)
_TERM_SHAPE = re.compile(r"[a-z]+(?: [a-z]+){0,3}")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS vocabulary (term TEXT PRIMARY KEY, origin TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS doc (doc_id TEXT PRIMARY KEY, content_hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS fact (
    doc_id TEXT NOT NULL, subject TEXT NOT NULL, predicate TEXT NOT NULL, obj TEXT NOT NULL,
    quote TEXT NOT NULL, span_start INTEGER, span_end INTEGER,
    support_count INTEGER NOT NULL CHECK (support_count >= 1),
    PRIMARY KEY (doc_id, subject, predicate, obj));
CREATE TABLE IF NOT EXISTS quarantine (
    doc_id TEXT NOT NULL, fingerprint TEXT NOT NULL, reason TEXT NOT NULL);
"""


@dataclass(frozen=True)
class IngestResponse:
    status: int
    detail: str = ""
    loaded: int = 0
    quarantined: int = 0
    rejected: int = 0
    vocab_added: tuple[str, ...] = ()


def sign(key: bytes, timestamp: int, body: bytes) -> str:
    message = str(timestamp).encode("ascii") + b"." + body
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def merge_support(old: int, new: int) -> int:
    """Support is evidence seen, not events counted: a re-extraction must not inflate it."""
    return max(old, new)


@dataclass
class _Fact:
    subject: str
    predicate: str
    obj: str
    quote: str
    start: int | None
    end: int | None
    support: int

    @property
    def key(self) -> tuple[str, str, str]:
        return self.subject, self.predicate, self.obj


@dataclass
class _Screened:
    ok: list[_Fact] = field(default_factory=list)
    quarantined: list[tuple[str, str]] = field(default_factory=list)  # (fingerprint, reason)


def normalise(text: str) -> str:
    return collapse_ws(unicodedata.normalize("NFKC", text))


def pii_reason(*fields: str) -> str | None:
    for label, pattern in _PII:
        if any(pattern.search(f) for f in fields):
            return f"pii:{label}"
    return None


def _fingerprint(f: _Fact) -> str:
    """Quarantine keeps a hash, never the value itself."""
    return hashlib.sha256("|".join(f.key).encode("utf-8")).hexdigest()[:16]


def _int_or_none(value: object) -> bool:
    return value is None or (isinstance(value, int) and not isinstance(value, bool))


def _parse_fact(raw: object) -> _Fact | str:
    """Return a normalised fact, or an error string."""
    if not isinstance(raw, dict):
        return "fact must be an object"
    for name in ("subject", "predicate", "obj", "quote"):
        value = raw.get(name)
        if not isinstance(value, str) or not value.strip():
            return f"{name} must be a non-empty string"
        if NUL in value:
            return f"{name} contains a NUL byte"
    support = raw.get("support_count")
    if not isinstance(support, int) or isinstance(support, bool) or support < 1:
        return "support_count must be an integer >= 1"
    if not (_int_or_none(raw.get("start")) and _int_or_none(raw.get("end"))):
        return "start/end must be integers or null"
    return _Fact(normalise(raw["subject"]), normalise(raw["predicate"]).casefold(),
                 normalise(raw["obj"]), raw["quote"], raw.get("start"), raw.get("end"), support)


def _merge_duplicates(facts: list[_Fact]) -> list[_Fact]:
    merged: dict[tuple[str, str, str], _Fact] = {}
    for f in facts:
        prior = merged.get(f.key)
        if prior is None:
            merged[f.key] = f
        else:
            prior.support = merge_support(prior.support, f.support)
    return list(merged.values())


def screen_pii(facts: list[_Fact]) -> _Screened:
    out = _Screened()
    for f in facts:
        reason = pii_reason(f.subject, f.obj, f.quote)
        if reason is None:
            out.ok.append(f)
        else:
            out.quarantined.append((_fingerprint(f), reason))
    return out


class IngestService:
    def __init__(self, db_path: Path, key: bytes, *, open_vocabulary: bool = True,
                 clock: Callable[[], float] = time.time, tolerance: int = 300,
                 before_commit: Callable[[str], None] | None = None) -> None:
        self._path = db_path
        self._key = key
        self._open = open_vocabulary
        self._clock = clock
        self._tolerance = tolerance
        self._before_commit = before_commit
        self._lock = threading.Lock()
        with closing(sqlite3.connect(db_path)) as conn:
            conn.executescript(_SCHEMA)
            conn.executemany("INSERT OR IGNORE INTO vocabulary VALUES (?, 'seed')",
                             [(t,) for t in SEED_VOCABULARY])
            conn.commit()

    # -- public API ------------------------------------------------------------------
    def handle(self, body: bytes, headers: dict[str, str]) -> IngestResponse:
        denied = self._authenticate(body, headers)
        if denied is not None:
            return denied
        payload = json.loads(body)
        if not isinstance(payload, dict) or not isinstance(payload.get("facts"), list):
            return IngestResponse(400, "body must be an object with a facts list")
        doc_id, digest = payload.get("doc_id"), payload.get("content_hash")
        if not isinstance(doc_id, str) or not isinstance(digest, str):
            return IngestResponse(400, "doc_id and content_hash must be strings")
        parsed = [_parse_fact(r) for r in payload["facts"]]
        errors = [p for p in parsed if isinstance(p, str)]
        if errors:
            return IngestResponse(400, errors[0])
        facts = _merge_duplicates([p for p in parsed if isinstance(p, _Fact)])
        screened = screen_pii(facts)
        return self._write(doc_id, digest, screened)

    def vocabulary(self) -> dict[str, str]:
        with closing(sqlite3.connect(self._path)) as conn:
            return dict(conn.execute("SELECT term, origin FROM vocabulary"))

    def facts(self, doc_id: str) -> list[tuple[str, str, str, int]]:
        with closing(sqlite3.connect(self._path)) as conn:
            rows = conn.execute("SELECT subject, predicate, obj, support_count FROM fact"
                                " WHERE doc_id = ? ORDER BY subject, predicate, obj", (doc_id,))
            return list(rows)

    def quarantined(self, doc_id: str) -> list[tuple[str, str]]:
        with closing(sqlite3.connect(self._path)) as conn:
            rows = conn.execute("SELECT fingerprint, reason FROM quarantine WHERE doc_id = ?"
                                " ORDER BY fingerprint", (doc_id,))
            return list(rows)

    # -- internals -------------------------------------------------------------------
    def _authenticate(self, body: bytes, headers: dict[str, str]) -> IngestResponse | None:
        stamp = headers.get("x-timestamp", "")
        given = headers.get("x-signature", "")
        if not stamp.isdigit():
            return IngestResponse(401, "missing or malformed timestamp")
        if abs(self._clock() - int(stamp)) > self._tolerance:
            return IngestResponse(401, "stale timestamp")
        expected = sign(self._key, int(stamp), body)
        if not hmac.compare_digest(expected, given):
            return IngestResponse(401, "bad signature")
        return None

    def _admit(self, conn: sqlite3.Connection, term: str, added: list[str]) -> bool:
        known = conn.execute("SELECT 1 FROM vocabulary WHERE term = ?", (term,)).fetchone()
        if known is not None:
            return True
        if not self._open or _TERM_SHAPE.fullmatch(term) is None or len(term) > 40:
            return False
        conn.execute("INSERT OR IGNORE INTO vocabulary VALUES (?, 'open')", (term,))
        added.append(term)
        return True

    @contextmanager
    def _atomic(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self._path, timeout=10, isolation_level=None)
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        else:
            conn.execute("COMMIT")
        finally:
            conn.close()

    def _write(self, doc_id: str, digest: str, screened: _Screened) -> IngestResponse:
        added: list[str] = []
        rejected = 0
        with self._lock, self._atomic() as conn:
            accepted: list[_Fact] = []
            for f in screened.ok:
                if self._admit(conn, f.predicate, added):
                    accepted.append(f)
                else:
                    rejected += 1
            self._replace_doc(conn, doc_id, digest, accepted, screened.quarantined)
            if self._before_commit is not None:
                self._before_commit(doc_id)
        return IngestResponse(200, "ok", len(accepted), len(screened.quarantined), rejected,
                              tuple(added))

    @staticmethod
    def _replace_doc(conn: sqlite3.Connection, doc_id: str, digest: str, facts: list[_Fact],
                     quarantined: list[tuple[str, str]]) -> None:
        keep = {f.key for f in facts}
        have = conn.execute("SELECT subject, predicate, obj FROM fact WHERE doc_id = ?", (doc_id,))
        for key in [row for row in have if row not in keep]:
            conn.execute("DELETE FROM fact WHERE doc_id = ? AND subject = ? AND predicate = ?"
                         " AND obj = ?", (doc_id, *key))
        conn.executemany(
            """INSERT INTO fact VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT (doc_id, subject, predicate, obj) DO UPDATE SET
                 quote = excluded.quote, span_start = excluded.span_start,
                 span_end = excluded.span_end,
                 support_count = max(support_count, excluded.support_count)""",
            [(doc_id, f.subject, f.predicate, f.obj, f.quote, f.start, f.end, f.support)
             for f in facts])
        conn.execute("DELETE FROM quarantine WHERE doc_id = ?", (doc_id,))
        conn.executemany("INSERT INTO quarantine VALUES (?, ?, ?)",
                         [(doc_id, fp, why) for fp, why in quarantined])
        conn.execute("INSERT OR REPLACE INTO doc VALUES (?, ?)", (doc_id, digest))
