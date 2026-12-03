"""Walk the agent over a generated production-scale graph (about 1.1M nodes), then compare the two ingest strategies.

uv run grant-graph-demo

Everything here is synthetic and offline: a seeded generator builds the graph and
a scripted policy stands in for the model. Timings are measured on whatever
machine runs this; they are example numbers, not production figures.
"""

from __future__ import annotations

import time

from grant_graph.agent import Agent, AgentResult
from grant_graph.graph import Graph
from grant_graph.ingest import (
    connect,
    counting,
    index_exists,
    ingest_bulk,
    ingest_naive,
    sample_documents,
)
from grant_graph.policy import RulePolicy
from grant_graph.synthetic import GeneratorConfig, generate

PROFILE = {
    "region": "north",
    "sector": "trees",
    "headcount": 12,
    "turnover_k": 180,
    "years_trading": 4,
    "project_cost_k": 60,
    "registered_charity": True,
    "has_insurance": True,
    # site_area_ha and prior_award deliberately not supplied
}
QUESTION = "Which grants could we apply for to plant trees and restore wildlife habitat?"


def _trace(result: AgentResult) -> None:
    for event in result.trace:
        print(f"  {event.step:>2} {event.kind:<10} {event.detail[:100]}")


def _walk(title: str, graph: Graph, policy: RulePolicy, cap: int, *, full: bool) -> None:
    start = time.perf_counter()
    result = Agent(graph, policy, max_iterations=cap).run(QUESTION, PROFILE)
    ms = (time.perf_counter() - start) * 1000
    print(f"\n== {title} (cap {cap}) ==")
    _trace(result)
    print()
    match full:
        case True:
            print(result.report())
        case False:
            print(f"stopped: {result.stop_reason}; assessed {len(result.ranked)} of {result.matched} matching")
            print(f"summary: {result.summary}")
    print(f"walk time: {ms:.1f} ms (example, this machine)")


def _ingest_demo(graph: Graph, n: int, repeats: int = 3) -> None:
    """Best of ``repeats`` for the time; statement counts are identical every run."""
    docs = sample_documents(graph, n)
    nodes = sum(len(d.nodes) for d in docs)
    edges = sum(len(d.edges) for d in docs)
    sections = sum(len(d.sections) for d in docs)
    print(f"\n{n} documents: {nodes} nodes, {edges} edges, {sections} sections")
    for name, run in (
        ("naive (per-row lookup + write)", lambda c: ingest_naive(c, docs)),
        ("bulk (drop index, upsert, rebuild)", lambda c: ingest_bulk(c, docs, chunk_size=5_000)),
    ):
        best = float("inf")
        for _ in range(repeats):
            conn = connect()
            with counting(conn) as counter:
                start = time.perf_counter()
                run(conn)
                best = min(best, time.perf_counter() - start)
        print(
            f"  {name:<36} {counter.count:>8} statements ({counter.count / n:6.2f}/doc), "
            f"{best * 1000:8.1f} ms (best of {repeats}), index present: {index_exists(conn)}"
        )


def main() -> None:
    start = time.perf_counter()
    graph = generate(GeneratorConfig.production())
    counts = graph.counts()
    print(
        f"generated graph in {time.perf_counter() - start:.2f} s (seed {GeneratorConfig.production().seed}): "
        f"{sum(counts['nodes'].values()):,} nodes, {sum(counts['edges'].values()):,} edges"
    )
    print(f"  nodes: {counts['nodes']}")
    print(f"  edges: {counts['edges']}")
    _walk("walk 1: two candidates", graph, RulePolicy(candidates=2), 14, full=True)
    _walk("walk 2: three candidates hit the cap", graph, RulePolicy(candidates=3), 14, full=False)
    _walk("walk 3: wide tour of every tool", graph, RulePolicy(candidates=2, explore=True), 40, full=False)
    print("\n== ingest, example benchmark (SQLite stand-in, this machine) ==")
    for n in (20, 2_000):
        _ingest_demo(graph, n)


if __name__ == "__main__":
    main()
