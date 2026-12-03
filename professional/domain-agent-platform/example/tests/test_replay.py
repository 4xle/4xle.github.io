import asyncio
import json
import sqlite3

import pytest

from domainagent.cli import EXIT_ERROR, EXIT_OK, main
from domainagent.replay import fixture_from_session, replay_fixture
from domainagent.replay_mode import is_replay_mode, skip_if_replay_mode
from domainagent.scrub import Pseudonymiser
from domainagent.session import read_session
from domainagent.toy import build_agent
from domainagent.upsert import UnsafeTarget, check_stage_safety, init_schema, upsert_conversation

SALT = b"test-salt"


def test_pseudonyms_are_deterministic_and_salted():
    a, b = Pseudonymiser(SALT), Pseudonymiser(SALT)
    assert a.email("Bee@Keeper.test") == b.email("bee@keeper.test")
    assert a.phone("+44 7700 900123") == b.phone("+44-7700-900123")
    assert a.email("x@y.test") != Pseudonymiser(b"other").email("x@y.test")
    assert a.email("x@y.test") != a.email("z@y.test")


def test_pseudonyms_hide_the_original_and_are_stable_under_rescrub():
    p = Pseudonymiser(SALT)
    once = p.email("bee@keeper.test")
    assert "keeper" not in once and p.email(once) == once


def test_text_scrub_keeps_short_numbers():
    p = Pseudonymiser(SALT)
    cleaned = p.text("mail bee@keeper.test or call +44 7700 900123 about 38 frames on 2026-03-02")
    assert "keeper" not in cleaned and "7700" not in cleaned
    assert "38 frames" in cleaned and "2026-03-02" in cleaned


def test_record_scrubs_named_fields_only():
    row = Pseudonymiser(SALT).record({"email": "a@b.test", "note": "keep"}, {"email": "email"})
    assert row["note"] == "keep" and row["email"].endswith("@example.invalid")


def make_fixture(tmp_path):
    path = tmp_path / "s.jsonl"
    prod = build_agent(session_path=path)
    prod.run_turn("Please book an inspection for hive h1, mail bee@keeper.test")
    prod.run_turn("What is the status of hive h1?")
    fixture = fixture_from_session(
        read_session(path),
        Pseudonymiser(SALT),
        conversation_id="c1",
        account_id="tenant-a",
        email="bee@keeper.test",
    )
    return prod, fixture


def test_fixture_is_scrubbed(tmp_path):
    _, fixture = make_fixture(tmp_path)
    blob = json.dumps(fixture)
    assert "keeper" not in blob and "tenant-a" not in blob
    assert [t["tools"] for t in fixture["turns"]] == [["book_inspection"], ["hive_status"]]


def test_idempotent_upsert_and_stale_turn_removal():
    conn = sqlite3.connect(":memory:")
    init_schema(conn)
    convo = {
        "id": "c",
        "account_id": "a",
        "email": "e",
        "turns": [
            {"index": 0, "prompt": "p0", "response": "r0"},
            {"index": 1, "prompt": "p1", "response": "r1"},
        ],
    }
    upsert_conversation(conn, convo)
    upsert_conversation(conn, convo)
    assert conn.execute("SELECT COUNT(*) FROM turns").fetchone()[0] == 2
    assert conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0] == 1
    shorter = dict(convo, email="e2", turns=[{"index": 0, "prompt": "p0", "response": "new"}])
    upsert_conversation(conn, shorter)
    assert conn.execute("SELECT response FROM turns").fetchall() == [("new",)]
    assert conn.execute("SELECT email FROM conversations").fetchone() == ("e2",)


def test_stage_guard():
    check_stage_safety("local", "sqlite:///dev.db")
    for stage, url in (("production", "x"), ("local", "postgres://prod-db/x"), ("", "x")):
        with pytest.raises(UnsafeTarget):
            check_stage_safety(stage, url)


def test_replay_mode_matches_exact_string_only(monkeypatch):
    for value, expected in (
        ("1", True),
        ("true", False),
        ("yes", False),
        ("0", False),
        ("", False),
    ):
        monkeypatch.setenv("REPLAY_MODE", value)
        assert is_replay_mode() is expected
    monkeypatch.delenv("REPLAY_MODE")
    assert is_replay_mode() is False


def test_decorator_suppresses_sync_and_async(monkeypatch):
    calls = []

    @skip_if_replay_mode
    def sync(x):
        calls.append(x)
        return x

    @skip_if_replay_mode
    async def aio(x):
        calls.append(x)
        return x

    monkeypatch.setenv("REPLAY_MODE", "1")
    assert sync(1) is None and asyncio.run(aio(2)) is None and calls == []
    monkeypatch.setenv("REPLAY_MODE", "true")  # not exactly "1": runs
    assert sync(3) == 3 and asyncio.run(aio(4)) == 4 and calls == [3, 4]


def test_replay_suppresses_side_effects_and_diffs_per_turn(tmp_path, monkeypatch):
    monkeypatch.delenv("REPLAY_MODE", raising=False)
    prod, fixture = make_fixture(tmp_path)
    assert prod.outbox == ["inspection booked for h1"]
    dev = build_agent()
    diffs = replay_fixture(fixture, dev)
    assert dev.outbox == []
    assert all(d.tools_match for d in diffs)
    assert is_replay_mode() is False  # restored afterwards
    fixture["turns"][1]["tools"] = ["forage_calendar"]
    assert replay_fixture(fixture, build_agent())[1].tools_match is False


def test_cli_extract_and_run(tmp_path, capsys):
    session = tmp_path / "c1.jsonl"
    assert main(["chat", "Status of hive h1", "--session", str(session)]) == EXIT_OK
    out = tmp_path / "fixture.json"
    assert main(["replay-extract", "--session", str(session), "--out", str(out)]) == EXIT_OK
    db = tmp_path / "dev.db"
    assert main(["replay-run", "--fixture", str(out), "--db", str(db)]) == EXIT_OK
    assert main(["replay-run", "--fixture", str(out), "--db", str(db)]) == EXIT_OK
    assert sqlite3.connect(db).execute("SELECT COUNT(*) FROM turns").fetchone()[0] == 1
    assert (
        main(["replay-run", "--fixture", str(out), "--db", str(db), "--stage", "production"])
        == EXIT_ERROR
    )
    assert (
        main(["replay-extract", "--session", str(tmp_path / "none.jsonl"), "--out", str(out)])
        == EXIT_ERROR
    )
