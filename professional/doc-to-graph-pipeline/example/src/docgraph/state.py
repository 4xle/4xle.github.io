"""Working-state store: documents, sections, per-document phase markers, clusters."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from docgraph.models import RawFact, Span, StagedFact
from docgraph.text import content_hash

PHASES = ("ingest", "dedup", "cluster", "extract", "anchor", "load")
# Phases whose markers apply to every document, duplicates included.
ALL_DOC_PHASES = ("ingest", "dedup")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS doc (
    doc_id TEXT PRIMARY KEY, path TEXT NOT NULL, content_hash TEXT NOT NULL,
    nul_count INTEGER NOT NULL, text TEXT NOT NULL, duplicate_of TEXT);
CREATE TABLE IF NOT EXISTS section (
    section_id TEXT PRIMARY KEY, doc_id TEXT NOT NULL, ordinal INTEGER NOT NULL,
    text TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS phase_done (
    doc_id TEXT NOT NULL, phase TEXT NOT NULL, PRIMARY KEY (doc_id, phase));
CREATE TABLE IF NOT EXISTS cluster (
    section_id TEXT PRIMARY KEY, cluster_id INTEGER NOT NULL,
    rep_section TEXT, rep_key TEXT);
CREATE TABLE IF NOT EXISTS extraction_done (rep_key TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS extraction_fact (
    rep_key TEXT NOT NULL, subject TEXT NOT NULL, predicate TEXT NOT NULL,
    obj TEXT NOT NULL, quote TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS staged (
    doc_id TEXT NOT NULL, section_id TEXT NOT NULL, subject TEXT NOT NULL,
    predicate TEXT NOT NULL, obj TEXT NOT NULL, quote TEXT NOT NULL,
    span_start INTEGER, span_end INTEGER, method TEXT);
"""


class WorkStore:
    def __init__(self, path: Path) -> None:
        self._conn = sqlite3.connect(path)
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._conn:
            yield self._conn

    # -- documents -------------------------------------------------------------------
    def put_doc(self, doc_id: str, path: str, digest: str, nuls: int, text: str,
                sections: list[str]) -> None:
        with self.transaction() as c:
            c.execute("DELETE FROM section WHERE doc_id = ?", (doc_id,))
            c.execute("INSERT OR REPLACE INTO doc VALUES (?, ?, ?, ?, ?, NULL)",
                      (doc_id, path, digest, nuls, text))
            c.executemany("INSERT INTO section VALUES (?, ?, ?, ?)",
                          [(f"{doc_id}#{i}", doc_id, i, s) for i, s in enumerate(sections)])
            c.execute("DELETE FROM phase_done WHERE doc_id = ?", (doc_id,))
            c.execute("INSERT INTO phase_done VALUES (?, 'ingest')", (doc_id,))

    def doc_ids(self) -> list[str]:
        return [r[0] for r in self._conn.execute("SELECT doc_id FROM doc ORDER BY doc_id")]

    def doc_row(self, doc_id: str) -> tuple[str, int, str, str | None]:
        return self._conn.execute(
            "SELECT content_hash, nul_count, text, duplicate_of FROM doc WHERE doc_id = ?",
            (doc_id,)).fetchone()

    def resolve_duplicates(self) -> int:
        """Canonical doc = lowest id per content hash. Returns the duplicate count."""
        with self.transaction() as c:
            c.execute("UPDATE doc SET duplicate_of = NULL")
            c.execute("""UPDATE doc SET duplicate_of = (
                SELECT MIN(d2.doc_id) FROM doc d2 WHERE d2.content_hash = doc.content_hash)
                WHERE doc_id <> (SELECT MIN(d2.doc_id) FROM doc d2
                                 WHERE d2.content_hash = doc.content_hash)""")
            c.execute("INSERT OR REPLACE INTO phase_done SELECT doc_id, 'dedup' FROM doc")
        return self._conn.execute(
            "SELECT COUNT(*) FROM doc WHERE duplicate_of IS NOT NULL").fetchone()[0]

    # -- markers ---------------------------------------------------------------------
    def mark(self, doc_id: str, phase: str) -> None:
        with self.transaction() as c:
            c.execute("INSERT OR REPLACE INTO phase_done VALUES (?, ?)", (doc_id, phase))

    def clear_markers(self, phases: tuple[str, ...]) -> None:
        with self.transaction() as c:
            c.executemany("DELETE FROM phase_done WHERE phase = ?", [(p,) for p in phases])

    def pending(self, phase: str) -> list[str]:
        scope = "" if phase in ALL_DOC_PHASES else "AND d.duplicate_of IS NULL"
        rows = self._conn.execute(
            f"""SELECT d.doc_id FROM doc d WHERE NOT EXISTS (
                SELECT 1 FROM phase_done p WHERE p.doc_id = d.doc_id AND p.phase = ?)
                {scope} ORDER BY d.doc_id""", (phase,))
        return [r[0] for r in rows]

    def done_count(self, phase: str) -> int:
        return self._conn.execute(
            "SELECT COUNT(*) FROM phase_done WHERE phase = ?", (phase,)).fetchone()[0]

    # -- sections and clusters -------------------------------------------------------
    def sections_of(self, doc_id: str) -> list[tuple[str, str]]:
        rows = self._conn.execute(
            "SELECT section_id, text FROM section WHERE doc_id = ? ORDER BY ordinal", (doc_id,))
        return [(r[0], r[1]) for r in rows]

    def section_text(self, section_id: str) -> str:
        return self._conn.execute(
            "SELECT text FROM section WHERE section_id = ?", (section_id,)).fetchone()[0]

    def iter_canonical_sections(self) -> Iterator[tuple[str, str]]:
        """A fresh server-side cursor each call: this is what makes two passes cheap."""
        cur = self._conn.cursor()
        cur.execute("""SELECT s.section_id, s.text FROM section s JOIN doc d USING (doc_id)
                       WHERE d.duplicate_of IS NULL ORDER BY s.section_id""")
        yield from cur

    def section_count(self, canonical_only: bool = True) -> int:
        scope = "JOIN doc d USING (doc_id) WHERE d.duplicate_of IS NULL" if canonical_only else ""
        return self._conn.execute(f"SELECT COUNT(*) FROM section s {scope}").fetchone()[0]

    def cluster_of(self, section_id: str) -> tuple[str, str]:
        return self._conn.execute(
            "SELECT rep_section, rep_key FROM cluster WHERE section_id = ?",
            (section_id,)).fetchone()

    def cluster_count(self) -> int:
        return self._conn.execute("SELECT COUNT(DISTINCT cluster_id) FROM cluster").fetchone()[0]

    # -- extraction cache (keyed by representative text, so it survives re-clustering) -
    def has_extraction(self, rep_key: str) -> bool:
        return self._conn.execute(
            "SELECT 1 FROM extraction_done WHERE rep_key = ?", (rep_key,)).fetchone() is not None

    def put_extraction(self, rep_key: str, facts: list[RawFact]) -> None:
        with self.transaction() as c:
            c.executemany("INSERT INTO extraction_fact VALUES (?, ?, ?, ?, ?)",
                          [(rep_key, f.subject, f.predicate, f.obj, f.quote) for f in facts])
            c.execute("INSERT OR REPLACE INTO extraction_done VALUES (?)", (rep_key,))

    def extraction(self, rep_key: str) -> list[RawFact]:
        rows = self._conn.execute(
            "SELECT subject, predicate, obj, quote FROM extraction_fact WHERE rep_key = ?"
            " ORDER BY rowid", (rep_key,))
        return [RawFact(*r) for r in rows]

    # -- staged facts ----------------------------------------------------------------
    def replace_staged(self, doc_id: str, facts: list[StagedFact]) -> None:
        rows = []
        for s in facts:
            span = s.span
            rows.append((doc_id, s.section_id, s.fact.subject, s.fact.predicate, s.fact.obj,
                         s.fact.quote, span.start if span else None, span.end if span else None,
                         span.method if span else None))
        with self.transaction() as c:
            c.execute("DELETE FROM staged WHERE doc_id = ?", (doc_id,))
            c.executemany("INSERT INTO staged VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)

    def staged(self, doc_id: str) -> list[StagedFact]:
        rows = self._conn.execute(
            "SELECT section_id, subject, predicate, obj, quote, span_start, span_end, method"
            " FROM staged WHERE doc_id = ? ORDER BY rowid", (doc_id,))
        out = []
        for sid, s, p, o, q, a, b, m in rows:
            span = Span(a, b, m) if a is not None else None
            out.append(StagedFact(sid, RawFact(s, p, o, q), span))
        return out

    def verify_hashes(self) -> list[str]:
        """Doc ids whose stored text no longer hashes to the stored content hash."""
        rows = self._conn.execute("SELECT doc_id, content_hash, text FROM doc")
        return [d for d, h, t in rows if content_hash(t) != h]
