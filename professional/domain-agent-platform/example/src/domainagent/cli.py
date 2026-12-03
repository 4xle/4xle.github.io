"""Command line: run evals, gate on regressions, compare, A/B, chat, and replay."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Sequence

from domainagent.ab import format_rows, run_ab, verdict_on_ablation
from domainagent.evals import EXAMPLE_NOTE, StubJudge, mean, run_suite
from domainagent.replay import fixture_from_session, format_diffs, replay_fixture
from domainagent.scrub import Pseudonymiser
from domainagent.session import read_session
from domainagent.store import ExperimentStore, deltas, make_experiment, regressions
from domainagent.toy import VARIANTS, build_agent, toy_cases
from domainagent.upsert import UnsafeTarget, check_stage_safety, init_schema, upsert_conversation

EXIT_OK = 0
EXIT_REGRESSION = 1
EXIT_ERROR = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="domainagent", description=EXAMPLE_NOTE)
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name: str, *flags: tuple[str, dict]) -> None:
        command = sub.add_parser(name)
        for flag, options in flags:
            command.add_argument(flag, **options)

    store = ("--store", {"type": Path, "default": Path("experiments")})
    name = ("--name", {"required": True})
    add(
        "run",
        store,
        name,
        ("--agent", {"default": "plain", "choices": VARIANTS}),
        ("--suite", {"default": "boundary", "choices": ("boundary", "faithfulness")}),
    )
    add("set-baseline", store, name)
    add("check-regression", store, name)
    add("compare", store, ("--a", {"required": True}), ("--b", {"required": True}))
    add("ab")
    add("chat", ("text", {}), ("--session", {"type": Path}), ("--tenant", {"default": "tenant-a"}))
    salt = ("--salt", {"default": "example-salt"})
    add(
        "replay-extract",
        ("--session", {"type": Path, "required": True}),
        ("--out", {"type": Path, "required": True}),
        salt,
    )
    add(
        "replay-run",
        ("--fixture", {"type": Path, "required": True}),
        ("--db", {"type": Path, "required": True}),
        ("--stage", {"default": "local"}),
        ("--agent", {"default": "plain", "choices": VARIANTS}),
    )
    return parser


def cmd_run(args: argparse.Namespace) -> int:
    scores = run_suite(build_agent(args.agent), toy_cases(), StubJudge(), args.suite)
    store = ExperimentStore(args.store)
    store.save(make_experiment(args.name, args.agent, args.suite, scores))
    print(f"{args.name}: {args.suite} mean {mean(scores):.2f} ({EXAMPLE_NOTE})")
    return EXIT_OK


def cmd_set_baseline(args: argparse.Namespace) -> int:
    if not ExperimentStore(args.store).set_baseline(args.name):
        print(f"no experiment named {args.name}", file=sys.stderr)
        return EXIT_ERROR
    print(f"baseline is now {args.name}")
    return EXIT_OK


def cmd_check_regression(args: argparse.Namespace) -> int:
    store = ExperimentStore(args.store)
    current = store.load(args.name)
    if current is None:
        print(f"no experiment named {args.name}", file=sys.stderr)
        return EXIT_ERROR
    meta = current["metadata"]
    baseline = store.find_baseline(meta["agent"], meta["suite"])
    if baseline is None:
        print("no baseline for this agent and suite", file=sys.stderr)
        return EXIT_ERROR
    found = regressions(deltas(baseline, current))
    for item in found:
        print(f"REGRESSION {item.case_id}: {item.baseline:.2f} -> {item.current:.2f}")
    print("regression gate: " + ("FAIL" if found else "ok"))
    return EXIT_REGRESSION if found else EXIT_OK


def cmd_compare(args: argparse.Namespace) -> int:
    store = ExperimentStore(args.store)
    first, second = store.load(args.a), store.load(args.b)
    if first is None or second is None:
        print("both experiments must exist", file=sys.stderr)
        return EXIT_ERROR
    for item in deltas(first, second):
        print(f"{item.case_id:<10} {item.baseline:.2f} -> {item.current:.2f}")
    return EXIT_OK


def cmd_ab(args: argparse.Namespace) -> int:
    variants = {name: build_agent(name) for name in VARIANTS}
    rows = run_ab(variants, toy_cases(), StubJudge())
    print(format_rows(rows))
    by_name = {row.name: row for row in rows}
    print(verdict_on_ablation(by_name["hints"], by_name["plain"]))
    print(f"({EXAMPLE_NOTE})")
    return EXIT_OK


def cmd_chat(args: argparse.Namespace) -> int:
    agent = build_agent(session_path=args.session, tenant=args.tenant)
    print(agent.run_turn(args.text).text)
    return EXIT_OK


def cmd_replay_extract(args: argparse.Namespace) -> int:
    records = read_session(args.session)
    if not records:
        print("session is empty or missing", file=sys.stderr)
        return EXIT_ERROR
    pseud = Pseudonymiser(args.salt.encode("utf-8"))
    fixture = fixture_from_session(
        records,
        pseud,
        conversation_id=args.session.stem,
        account_id="tenant-a",
        email="keeper@example.com",
    )
    args.out.write_text(json.dumps(fixture, indent=2, sort_keys=True), encoding="utf-8")
    print(f"wrote {len(fixture['turns'])} scrubbed turns to {args.out}")
    return EXIT_OK


def cmd_replay_run(args: argparse.Namespace) -> int:
    try:
        check_stage_safety(args.stage, str(args.db))
    except UnsafeTarget as error:
        print(f"refused: {error}", file=sys.stderr)
        return EXIT_ERROR
    fixture = json.loads(args.fixture.read_text(encoding="utf-8"))
    conn = sqlite3.connect(args.db)
    try:
        init_schema(conn)
        upsert_conversation(conn, fixture)
    finally:
        conn.close()
    print(format_diffs(replay_fixture(fixture, build_agent(args.agent))))
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    match args.command:
        case "run":
            return cmd_run(args)
        case "set-baseline":
            return cmd_set_baseline(args)
        case "check-regression":
            return cmd_check_regression(args)
        case "compare":
            return cmd_compare(args)
        case "ab":
            return cmd_ab(args)
        case "chat":
            return cmd_chat(args)
        case "replay-extract":
            return cmd_replay_extract(args)
        case "replay-run":
            return cmd_replay_run(args)
        case _:
            return EXIT_ERROR
