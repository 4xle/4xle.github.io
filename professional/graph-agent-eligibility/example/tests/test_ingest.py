import sqlite3
from dataclasses import replace

import pytest
from grant_graph.graph import Graph
from grant_graph.ingest import (
    Document,
    connect,
    counting,
    index_exists,
    ingest_bulk,
    ingest_naive,
    sample_documents,
)


def snapshot(conn: sqlite3.Connection) -> dict[str, list[tuple]]:
    return {
        "node": conn.execute("SELECT * FROM node ORDER BY id").fetchall(),
        "edge": conn.execute("SELECT * FROM edge ORDER BY src, rel, dst").fetchall(),
        "section": conn.execute(
            "SELECT s.id, s.doc_id, s.body, v.bucket, v.embedding FROM section s "
            "JOIN section_vector v ON v.section_id = s.id ORDER BY s.id"
        ).fetchall(),
    }


def naive_statements(docs: list[Document]) -> int:
    nodes = sum(len(d.nodes) for d in docs)
    edges = sum(len(d.edges) for d in docs)
    sections = sum(len(d.sections) for d in docs)
    return 2 + 2 * nodes + 2 * edges + 4 * sections  # BEGIN + per-row + COMMIT


@pytest.mark.parametrize("n", [1, 20, 120])
def test_statement_counts(small: Graph, n: int) -> None:
    docs = sample_documents(small, n, seed=1)
    naive, bulk = connect(), connect()
    with counting(naive) as c_naive:
        ingest_naive(naive, docs)
    with counting(bulk) as c_bulk:
        ingest_bulk(bulk, docs, chunk_size=8_000)
    # Shared rules appear in many documents, so the naive path re-checks them every time.
    assert c_naive.count == naive_statements(docs)
    assert c_bulk.count == 8
    assert c_bulk.statements == ["BEGIN", "DROP"] + ["INSERT"] * 4 + ["CREATE", "COMMIT"]
    assert c_naive.count / n > 25  # tens of statements per document, naive


def test_chunking_adds_one_statement_per_extra_chunk_per_table(small: Graph) -> None:
    docs = sample_documents(small, 40, seed=1)
    conn = connect()
    with counting(conn) as counter:
        ingest_bulk(conn, docs, chunk_size=100)
    nodes = len({n.id for d in docs for n in d.nodes})
    edges = len({(e.src, e.rel, e.dst) for d in docs for e in d.edges})
    sections = len({s.id for d in docs for s in d.sections})
    chunks = lambda rows: -(-rows // 100)  # noqa: E731
    assert counter.count == 4 + chunks(nodes) + chunks(edges) + 2 * chunks(sections)


def test_both_strategies_produce_identical_rows_and_keep_the_index(small: Graph) -> None:
    docs = sample_documents(small, 60, seed=2)
    naive, bulk = connect(), connect()
    ingest_naive(naive, docs)
    ingest_bulk(bulk, docs, chunk_size=8_000)
    assert snapshot(naive) == snapshot(bulk)
    assert index_exists(bulk)


def test_rerun_upserts_rather_than_duplicates(small: Graph) -> None:
    conn = connect()
    docs = sample_documents(small, 10, seed=3)
    ingest_bulk(conn, docs, chunk_size=8_000)
    before = snapshot(conn)
    edited = [
        replace(d, sections=tuple(replace(s, body="revised") for s in d.sections))
        if i % 2 == 0
        else d
        for i, d in enumerate(docs)
    ]
    ingest_bulk(conn, edited, chunk_size=8_000)
    after = snapshot(conn)
    assert len(after["section"]) == len(before["section"])
    assert after["node"] == before["node"]
    assert after["edge"] == before["edge"]
    revised = conn.execute("SELECT count(*) FROM section WHERE body = 'revised'").fetchone()[0]
    assert revised == sum(len(d.sections) for d in docs[::2])


def test_duplicate_ids_in_one_batch_keep_the_last(small: Graph) -> None:
    conn = connect()
    (doc,) = sample_documents(small, 1, seed=4)
    first = doc.sections[0]
    twin = replace(doc, sections=(replace(first, body="later"),))
    ingest_bulk(conn, [doc, twin], chunk_size=8_000)
    assert conn.execute("SELECT body FROM section WHERE id = ?", (first.id,)).fetchall() == [("later",)]


def test_bad_dimensions_are_rejected_before_any_sql(small: Graph) -> None:
    conn = connect()
    docs = sample_documents(small, 3, seed=5)
    bad_section = replace(docs[1].sections[0], embedding=(0.1, 0.2))
    docs[1] = replace(docs[1], sections=(bad_section, *docs[1].sections[1:]))
    with counting(conn) as counter, pytest.raises(ValueError, match=bad_section.id):
        ingest_bulk(conn, docs, chunk_size=8_000)
    assert counter.count == 0
    assert index_exists(conn)


def test_failed_load_rolls_back_rows_and_restores_the_index(small: Graph) -> None:
    conn = connect()
    ingest_bulk(conn, sample_documents(small, 10, seed=6), chunk_size=8_000)
    before = snapshot(conn)

    batch = sample_documents(small, 40, seed=7)
    poisoned = replace(batch[25].sections[0], body=None)  # type: ignore[arg-type]  # a row the DB rejects
    batch[25] = replace(batch[25], sections=(poisoned, *batch[25].sections[1:]))
    with pytest.raises(sqlite3.IntegrityError):
        ingest_bulk(conn, batch, chunk_size=8_000)

    assert snapshot(conn) == before
    assert index_exists(conn), "DROP INDEX must roll back with the failed load"
    assert not conn.in_transaction


@pytest.mark.parametrize("size", [0, -1, 8_001])
def test_chunk_size_must_be_in_range(size: int) -> None:
    with pytest.raises(ValueError, match="chunk_size"):
        ingest_bulk(connect(), [], chunk_size=size)
