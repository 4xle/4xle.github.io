"""Loading a scrubbed conversation into a dev database: idempotent, and refuses production."""

from __future__ import annotations

import sqlite3
from typing import Any, Mapping

SAFE_STAGES = frozenset({"local", "development", "test", "beta"})
PROD_MARKERS = ("prod", "live")

SCHEMA = (
    "CREATE TABLE IF NOT EXISTS conversations ("
    "id TEXT PRIMARY KEY, account_id TEXT NOT NULL, email TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS turns ("
    "conversation_id TEXT NOT NULL, idx INTEGER NOT NULL, prompt TEXT NOT NULL, "
    "response TEXT NOT NULL, PRIMARY KEY (conversation_id, idx))",
)


class UnsafeTarget(ValueError):
    """The write target is not a recognised dev stage."""


def check_stage_safety(stage: str, database_url: str) -> None:
    """Refuse to write unless the stage is a known dev stage and the URL has no prod marker."""
    if stage not in SAFE_STAGES:
        raise UnsafeTarget(f"stage {stage!r} is not a dev stage")
    lowered = database_url.lower()
    if any(marker in lowered for marker in PROD_MARKERS):
        raise UnsafeTarget("database URL looks like production")


def init_schema(conn: sqlite3.Connection) -> None:
    with conn:
        for statement in SCHEMA:
            conn.execute(statement)


def upsert_conversation(conn: sqlite3.Connection, conversation: Mapping[str, Any]) -> None:
    """Insert or update by primary key, and drop turns the new version no longer has."""
    turns = conversation["turns"]
    with conn:
        conn.execute(
            "INSERT INTO conversations (id, account_id, email) VALUES (?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET account_id = excluded.account_id, email = excluded.email",
            (conversation["id"], conversation["account_id"], conversation["email"]),
        )
        for turn in turns:
            conn.execute(
                "INSERT INTO turns (conversation_id, idx, prompt, response) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(conversation_id, idx) DO UPDATE SET "
                "prompt = excluded.prompt, response = excluded.response",
                (conversation["id"], turn["index"], turn["prompt"], turn["response"]),
            )
        conn.execute(
            "DELETE FROM turns WHERE conversation_id = ? AND idx >= ?",
            (conversation["id"], len(turns)),
        )
