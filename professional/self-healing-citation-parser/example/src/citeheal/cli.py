"""``citeheal demo``: replay a recorded scenario twice against a fresh parser store."""

from __future__ import annotations

import argparse
import json
import tempfile
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from citeheal.fakes import load_world
from citeheal.healer import Healer
from citeheal.models import Resolution, ResolveRequest
from citeheal.parsers import BracketParser
from citeheal.registry import ParserRegistry
from citeheal.replay import ReplayLLM
from citeheal.resolver import Resolver
from citeheal.sandbox import SubprocessSandbox
from citeheal.store import ParserStore


def load_requests(fixtures: Path) -> list[ResolveRequest]:
    scenario = json.loads((fixtures / "scenario.json").read_text(encoding="utf-8"))
    texts = {
        name: (fixtures / "blocks" / f"{name}.txt").read_text(encoding="utf-8")
        for names in scenario["sources"].values()
        for name in names
    }
    requests = []
    for item in scenario["requests"]:
        siblings = [n for n in scenario["sources"][item["source"]] if n != item["block"]]
        requests.append(
            ResolveRequest(
                source_id=item["source"],
                key=item["key"],
                block=texts[item["block"]],
                url=item.get("url"),
                sibling_blocks=tuple(texts[n] for n in siblings),
            )
        )
    return requests


def run_pass(fixtures: Path, store_dir: Path, timeout: float, label: str) -> list[Resolution]:
    fetcher, search = load_world(fixtures / "world.json")
    llm = ReplayLLM(fixtures / "llm")
    sandbox = SubprocessSandbox(timeout=timeout)
    store = ParserStore(store_dir)
    registry = ParserRegistry([BracketParser()], store, sandbox)
    resolver = Resolver(fetcher, search, llm, registry, Healer(llm, store, sandbox))
    results = [resolver.resolve(request) for request in load_requests(fixtures)]
    print_pass(label, results, resolver, llm, len(fetcher.calls), len(search.calls))
    return results


def print_pass(
    label: str,
    results: list[Resolution],
    resolver: Resolver,
    llm: ReplayLLM,
    fetches: int,
    searches: int,
) -> None:
    print(f"== {label} ==")
    for result in results:
        tier = result.tier.value if result.tier else "UNRESOLVED"
        print(f"  key {result.key:<5} {tier:<22} {result.url or '-'}")
    for source_id, outcome in resolver.heal_outcomes:
        verdict = "accepted" if outcome.accepted else "rejected"
        print(
            f"  heal {source_id}: {verdict} after {outcome.attempts} attempt(s): {outcome.reason}"
        )
    tiers = Counter(r.tier.value if r.tier else "unresolved" for r in results)
    calls = Counter(call.purpose for call in llm.calls)
    print(f"  resolved {sum(r.resolved for r in results)}/{len(results)}  tiers {dict(tiers)}")
    print(f"  llm calls {dict(calls)}  fetches {fetches}  searches {searches}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="citeheal")
    parser.add_argument("command", choices=["demo"])
    parser.add_argument("--fixtures", type=Path, default=Path("fixtures"))
    parser.add_argument("--store", type=Path, default=None, help="parser store (default: temp)")
    parser.add_argument("--timeout", type=float, default=3.0, help="sandbox seconds per run")
    args = parser.parse_args(argv)
    if not (args.fixtures / "scenario.json").is_file():
        parser.error(f"no scenario.json in {args.fixtures}")
    with tempfile.TemporaryDirectory(prefix="citeheal-store-") as scratch:
        store_dir = args.store or Path(scratch)
        run_pass(args.fixtures, store_dir, args.timeout, "pass 1: empty parser store")
        run_pass(args.fixtures, store_dir, args.timeout, "pass 2: same store, fresh process state")
    return 0
