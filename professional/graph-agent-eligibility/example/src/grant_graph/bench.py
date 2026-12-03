"""Benchmark the example at scale and print a markdown table.

uv run grant-graph-bench

All numbers are measured on the machine that runs it, on synthetic data, against
an in-memory SQLite stand-in. They are example benchmarks, not production figures.
"""

from __future__ import annotations

import random
import resource
import statistics
import sys
import time

from grant_graph.agent import Agent
from grant_graph.graph import Graph, Kind
from grant_graph.ingest import connect, counting, ingest_bulk, ingest_naive, sample_documents
from grant_graph.policy import RulePolicy
from grant_graph.synthetic import GeneratorConfig, generate
from grant_graph.tools import GraphTools

QUESTIONS = (
    "Which grants help us plant trees?",
    "What water or flood projects could we apply for?",
    "Any training or mentoring funding for our youth work?",
    "Find heritage and culture grants for a small charity.",
)


def _rss_mb() -> float:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    match sys.platform:
        case "darwin":
            return peak / 1e6  # bytes
        case _:
            return peak / 1e3  # kilobytes


def _profile(rng: random.Random) -> dict[str, object]:
    return {
        "region": rng.choice(("north", "south", "east", "west", "coastal", "central")),
        "sector": rng.choice(("trees", "water", "training", "heritage")),
        "headcount": rng.randint(1, 60),
        "turnover_k": rng.randint(10, 500),
        "years_trading": rng.randint(0, 15),
        "project_cost_k": rng.randint(5, 300),
        "registered_charity": rng.random() < 0.7,
        "has_insurance": rng.random() < 0.8,
    }


def _tool_latency(graph: Graph) -> list[tuple[str, float]]:
    """Median call time per tool, on arguments that touch real nodes."""
    tools = GraphTools(graph, {"region": "north", "headcount": 10})
    lid = "listing:00010"
    holders = tools.call("get_listing", {"listing_id": lid}).data["rule_holders"]
    practice = next(h for h in holders if h.startswith("practice:"))
    program = next(h for h in holders if h.startswith("funding_program:"))
    for h in holders:
        tools.call("read_rules", {"node_id": h})
    rule = tools.call("read_rules", {"node_id": practice}).data["rules"][0]["rule_id"]
    calls = {
        "stats": {},
        "get_node": {"node_id": lid},
        "neighbours": {"node_id": practice, "rel": "offers", "direction": "in"},
        "find_listings": {"region": "north", "topics": ["trees"]},
        "get_listing": {"listing_id": lid},
        "get_listing_documents": {"listing_id": lid},
        "get_sections": {"document_id": "document:00010"},
        "get_document_graph": {"document_id": "document:00010"},
        "get_listing_claims": {"listing_id": lid},
        "get_practice_canonical": {"practice_id": practice},
        "find_stackability": {"listing_id": lid},
        "read_section": {"section_id": "section:00010:0"},
        "search_text": {"query": "report"},
        "read_rules": {"node_id": lid},
        "filter_rules": {"attribute": "region", "op": "in"},
        "aggregate": {"metric": "listings_by_topic"},
        "listings_for_practice": {"practice_id": practice},
        "listings_for_program": {"program_id": program},
        "practice_programs": {"practice_id": practice},
        "rule_reach": {"rule_id": rule},
        "shortest_path": {"source": rule, "target": program},
        "shared_rules": {"a": lid, "b": "listing:00011"},
        "evaluate": {"listing_id": lid},
    }
    rows = []
    for name, args in calls.items():
        times = []
        for _ in range(5):
            start = time.perf_counter()
            result = tools.call(name, args)
            times.append((time.perf_counter() - start) * 1000)
            assert result.ok, (name, result.error)
        rows.append((name, statistics.median(times)))
    return rows


def _walks(graph: Graph, runs: int = 20) -> tuple[float, float, float]:
    rng = random.Random(11)
    times = []
    for i in range(runs):
        policy = RulePolicy(candidates=2, explore=i % 2 == 1)
        start = time.perf_counter()
        Agent(graph, policy, max_iterations=40).run(QUESTIONS[i % len(QUESTIONS)], _profile(rng))
        times.append((time.perf_counter() - start) * 1000)
    return statistics.median(times), min(times), max(times)


def main() -> None:
    start = time.perf_counter()
    graph = generate(GeneratorConfig.production())
    gen_s = time.perf_counter() - start
    counts = graph.counts()
    nodes, edges = sum(counts["nodes"].values()), sum(counts["edges"].values())
    print("# Example benchmark (synthetic production-scale data, this machine)\n")
    print("| measure | value |\n|---|---|")
    print(f"| listings | {counts['nodes']['listing']:,} |")
    print(f"| nodes / edges | {nodes:,} / {edges:,} |")
    print(f"| generation time | {gen_s:.2f} s |")
    print(f"| peak RSS after generation | {_rss_mb():.0f} MB |")
    graph.text_index  # build once, as the first search_text would
    med, lo, hi = _walks(graph)
    print(f"| agent walk, median (min-max) of 20 | {med:.1f} ms ({lo:.1f}-{hi:.1f}) |")
    print("\n| tool | median latency (ms) |\n|---|---|")
    for name, ms in _tool_latency(graph):
        print(f"| {name} | {ms:.3f} |")
    print("\n| documents | strategy | statements | statements/doc | time (ms) |\n|---|---|---|---|---|")
    for n, repeats in ((20, 3), (2_000, 3), (graph.count(Kind.LISTING), 1)):
        docs = sample_documents(graph, n)
        for name, run in (
            ("naive", lambda c, d=docs: ingest_naive(c, d)),
            ("bulk", lambda c, d=docs: ingest_bulk(c, d, chunk_size=5_000)),
        ):
            best = float("inf")
            for _ in range(repeats):
                conn = connect()
                with counting(conn) as counter:
                    t = time.perf_counter()
                    run(conn)
                    best = min(best, time.perf_counter() - t)
            print(f"| {n:,} | {name} | {counter.count:,} | {counter.count / n:.2f} | {best * 1000:.0f} |")


if __name__ == "__main__":
    main()
