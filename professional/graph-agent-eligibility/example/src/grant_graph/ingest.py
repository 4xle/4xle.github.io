"""Bulk-ingest of whole documents (graph nodes, edges, sections, vectors), two ways, on SQLite.

A document here is a listing plus everything that hangs off it: its section
nodes, its own rule nodes, the edges that connect them, and one embedded
section row per section.

``ingest_naive`` is the shape ORMs nudge you towards: per row, look it up, then
insert or update it. That is 2 statements per node, 2 per edge and 4 per section
(a section row plus its vector row), with the vector index maintained on every
write.

``ingest_bulk`` is the batch shape, in one transaction:

    BEGIN
    DROP INDEX            -- stop paying index maintenance per row
    INSERT ... VALUES (...), (...), ... ON CONFLICT ...   -- node, edge, section, vector (per chunk)
    CREATE INDEX          -- build it once over the final data
    COMMIT

With each table in one chunk that is 8 statements regardless of how many
documents are in the batch. SQLite has no HNSW index, so a B-tree over a coarse
locality-sensitive bucket stands in for it; the statement sequence is the one
you would run against Postgres with pgvector.
"""

from __future__ import annotations

import json
import random
import sqlite3
import struct
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import astuple, dataclass

from grant_graph.graph import Direction, Graph, Kind, Rel

DIM = 8
MAX_CHUNK = 8_000  # keeps rows x columns under SQLite's bound-parameter limit
INDEX_NAME = "section_vector_bucket"
_SCHEMA = f"""
CREATE TABLE node (
    id    TEXT PRIMARY KEY,
    kind  TEXT NOT NULL,
    name  TEXT NOT NULL,
    attrs TEXT NOT NULL
);
CREATE TABLE edge (
    src TEXT NOT NULL,
    rel TEXT NOT NULL,
    dst TEXT NOT NULL,
    PRIMARY KEY (src, rel, dst)
);
CREATE TABLE section (
    id      TEXT PRIMARY KEY,
    doc_id  TEXT NOT NULL,
    body    TEXT NOT NULL
);
CREATE TABLE section_vector (
    section_id TEXT PRIMARY KEY REFERENCES section(id),
    bucket     INTEGER NOT NULL,
    embedding  BLOB NOT NULL CHECK (length(embedding) = {DIM * 4})
);
CREATE INDEX {INDEX_NAME} ON section_vector(bucket);
"""
_CREATE_INDEX = f"CREATE INDEX {INDEX_NAME} ON section_vector(bucket)"


@dataclass(frozen=True)
class NodeRow:
    id: str
    kind: str
    name: str
    attrs: str  # JSON


@dataclass(frozen=True)
class EdgeRow:
    src: str
    rel: str
    dst: str


@dataclass(frozen=True)
class Section:
    id: str
    doc_id: str
    body: str
    embedding: tuple[float, ...]


@dataclass(frozen=True)
class Document:
    id: str
    nodes: tuple[NodeRow, ...]
    edges: tuple[EdgeRow, ...]
    sections: tuple[Section, ...]


def connect() -> sqlite3.Connection:
    """An in-memory database in autocommit mode, so BEGIN/COMMIT are explicit and visible."""
    conn = sqlite3.connect(":memory:", isolation_level=None)
    conn.executescript(_SCHEMA)
    return conn


def documents_from_graph(
    graph: Graph, listing_ids: Iterable[str], seed: int
) -> list[Document]:
    """One document per listing: it, its sections, its own rules, their edges, seeded embeddings."""
    rng = random.Random(seed)
    docs: list[Document] = []
    for lid in listing_ids:
        listing = graph.node(lid)
        documents = graph.neighbours(lid, Rel.DOCUMENTED_IN)
        sections = [
            s
            for d in documents
            for s in graph.neighbours(d.id, Rel.IN_DOCUMENT, Direction.IN)
        ]
        rules = graph.neighbours(lid, Rel.REQUIRES)
        nodes = [listing, *documents, *sections, *rules]
        owners = [lid, *(s.id for s in sections), *(r.id for r in rules)]
        docs.append(
            Document(
                id=lid,
                nodes=tuple(
                    NodeRow(
                        n.id,
                        str(n.kind),
                        n.name,
                        json.dumps({k: v for k, v in n.attrs.items() if k != "body"}),
                    )
                    for n in nodes
                ),
                edges=tuple(
                    EdgeRow(src, str(rel), dst)
                    for src in owners
                    for rel, dst in graph.edges_of(src)
                ),
                sections=tuple(
                    Section(
                        s.id,
                        lid,
                        str(s.attrs["body"]),
                        tuple(rng.uniform(-1, 1) for _ in range(DIM)),
                    )
                    for s in sections
                ),
            )
        )
    return docs


def sample_documents(graph: Graph, n: int, seed: int = 7) -> list[Document]:
    return documents_from_graph(
        graph, (x.id for x in graph.nodes_of(Kind.LISTING)[:n]), seed
    )


def bucket(embedding: Sequence[float]) -> int:
    """Sign bits of the first four dimensions: a toy locality-sensitive hash."""
    return sum(1 << i for i, x in enumerate(embedding[:4]) if x >= 0)


def _pack(embedding: Sequence[float]) -> bytes:
    return struct.pack(f"<{len(embedding)}f", *embedding)


class StatementCounter:
    """Counts statements SQLite actually executes (one per round trip in the client/server analogue)."""

    def __init__(self) -> None:
        self.statements: list[str] = []

    def __call__(self, sql: str) -> None:
        self.statements.append(sql.split(None, 2)[0].upper() if sql.strip() else "")

    @property
    def count(self) -> int:
        return len(self.statements)


@contextmanager
def counting(conn: sqlite3.Connection) -> Iterator[StatementCounter]:
    counter = StatementCounter()
    conn.set_trace_callback(counter)
    try:
        yield counter
    finally:
        conn.set_trace_callback(None)


def index_exists(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'index' AND name = ?", (INDEX_NAME,)
    ).fetchone()
    return row is not None


def check_dimensions(docs: Sequence[Document]) -> list[str]:
    return [s.id for d in docs for s in d.sections if len(s.embedding) != DIM]


def _exists(conn: sqlite3.Connection, table: str, where: str, params: tuple) -> bool:
    match conn.execute(f"SELECT 1 FROM {table} WHERE {where}", params).fetchone():
        case None:
            return False
        case _:
            return True


def ingest_naive(conn: sqlite3.Connection, docs: Sequence[Document]) -> None:
    conn.execute("BEGIN")
    for doc in docs:
        for n in doc.nodes:
            match _exists(conn, "node", "id = ?", (n.id,)):
                case True:
                    conn.execute(
                        "UPDATE node SET kind = ?, name = ?, attrs = ? WHERE id = ?",
                        (n.kind, n.name, n.attrs, n.id),
                    )
                case False:
                    conn.execute("INSERT INTO node VALUES (?, ?, ?, ?)", astuple(n))
        for e in doc.edges:
            match _exists(conn, "edge", "src = ? AND rel = ? AND dst = ?", astuple(e)):
                case True:
                    conn.execute(
                        "UPDATE edge SET src = ? WHERE src = ? AND rel = ? AND dst = ?",
                        (e.src, *astuple(e)),
                    )
                case False:
                    conn.execute("INSERT INTO edge VALUES (?, ?, ?)", astuple(e))
        for s in doc.sections:
            match _exists(conn, "section", "id = ?", (s.id,)):
                case True:
                    conn.execute(
                        "UPDATE section SET doc_id = ?, body = ? WHERE id = ?",
                        (s.doc_id, s.body, s.id),
                    )
                case False:
                    conn.execute(
                        "INSERT INTO section VALUES (?, ?, ?)", (s.id, s.doc_id, s.body)
                    )
            vec = (bucket(s.embedding), _pack(s.embedding), s.id)
            match _exists(conn, "section_vector", "section_id = ?", (s.id,)):
                case True:
                    conn.execute(
                        "UPDATE section_vector SET bucket = ?, embedding = ? WHERE section_id = ?",
                        vec,
                    )
                case False:
                    conn.execute(
                        "INSERT INTO section_vector (bucket, embedding, section_id) VALUES (?, ?, ?)",
                        vec,
                    )
    conn.execute("COMMIT")


def _last_wins[T](rows: Iterable[T], key: Callable[[T], object]) -> list[T]:
    # Postgres rejects an ON CONFLICT DO UPDATE that touches the same row twice in one
    # statement, so collapse duplicates first. SQLite tolerates it; we keep one rule for both.
    return list({key(r): r for r in rows}.values())


def _upsert(
    conn: sqlite3.Connection,
    table: str,
    columns: tuple[str, ...],
    conflict: tuple[str, ...],
    rows: Sequence[tuple],
    chunk_size: int,
) -> None:
    """Multi-row ``INSERT ... ON CONFLICT``, one statement per chunk of rows."""
    update = [c for c in columns if c not in conflict]
    match update:
        case []:
            tail = f" ON CONFLICT({', '.join(conflict)}) DO NOTHING"
        case _:
            sets = ", ".join(f"{c} = excluded.{c}" for c in update)
            tail = f" ON CONFLICT({', '.join(conflict)}) DO UPDATE SET {sets}"
    slots = "(" + ", ".join("?" * len(columns)) + ")"
    for start in range(0, len(rows), chunk_size):
        chunk = rows[start : start + chunk_size]
        sql = f"INSERT INTO {table} ({', '.join(columns)}) VALUES {', '.join([slots] * len(chunk))}{tail}"
        conn.execute(sql, [v for row in chunk for v in row])


def ingest_bulk(
    conn: sqlite3.Connection, docs: Sequence[Document], chunk_size: int
) -> None:
    """Drop the vector index, upsert in multi-row statements, rebuild the index once.

    Everything runs in one transaction. If any statement fails the rollback also
    undoes the DROP INDEX, so a failed load never leaves the table unindexed.
    """
    if not 1 <= chunk_size <= MAX_CHUNK:
        raise ValueError(f"chunk_size must be between 1 and {MAX_CHUNK}")
    if bad := check_dimensions(docs):
        raise ValueError(f"embedding dimension != {DIM} for: {', '.join(bad)}")
    nodes = _last_wins((n for d in docs for n in d.nodes), lambda n: n.id)
    edges = _last_wins((e for d in docs for e in d.edges), astuple)
    sections = _last_wins((s for d in docs for s in d.sections), lambda s: s.id)

    conn.execute("BEGIN")
    try:
        conn.execute(f"DROP INDEX IF EXISTS {INDEX_NAME}")
        _upsert(conn, "node", ("id", "kind", "name", "attrs"), ("id",), [astuple(n) for n in nodes], chunk_size)
        _upsert(conn, "edge", ("src", "rel", "dst"), ("src", "rel", "dst"), [astuple(e) for e in edges], chunk_size)
        _upsert(conn, "section", ("id", "doc_id", "body"), ("id",), [(s.id, s.doc_id, s.body) for s in sections], chunk_size)
        _upsert(
            conn,
            "section_vector",
            ("section_id", "bucket", "embedding"),
            ("section_id",),
            [(s.id, bucket(s.embedding), _pack(s.embedding)) for s in sections],
            chunk_size,
        )
        conn.execute(_CREATE_INDEX)
    except sqlite3.Error:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
