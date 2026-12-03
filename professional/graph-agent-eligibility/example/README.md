# grant-graph

A small re-implementation of a pattern I built in production: an agent that
walks a knowledge graph to answer "what am I eligible for?", scoring each rule as
**pass / fail / unknown** so that missing data never silently counts either way.
The domain here is invented (community grants).

```
region <--available_in-- listing --documented_in--> document <--in_document-- section
listing --requires-----> rule --grounded_in--> section   (own rules only)
listing --requires-----> rule
listing --offers-------> practice --requires--> rule
listing --funded_by----> funding_program --requires--> rule
```

A seeded generator (`synthetic.py`) builds 19,200 listings, 19,200 documents, about 1.06 million sections, 48,844 rule nodes,
8 regions, 160 practices and 120 funding programmes (1,143,274 nodes, 1,314,394 edges, the production scale).

## Run it

```bash
uv run grant-graph-demo   # generate the graph, three agent walks, ingest comparison
uv run grant-graph-bench  # benchmark: sizes, tool latencies, ingest at 20 / 2,000 / 19,200 docs (takes about 5 minutes)
uv run grant-graph-export-viz  # regenerate the data behind the browser explorer (about 7 MB gzip)
uv run pytest             # tests on a 300-listing fixture, no network
uv run pytest -m scale    # tests over the full production-scale graph
```

## Layout

| Module | What it does |
| --- | --- |
| `graph.py` | Typed adjacency-list graph (listing, document, section, rule, practice, funding_program, region) and a JSON loader (`data/sample_graph.json`, a small hand-written fixture). |
| `synthetic.py` | The seeded generator: same config, same graph. Includes shared "standard" rules and a small rate of deliberately malformed rules. |
| `queries.py` | Pure graph queries (aggregates, rule reach, shortest path, shared rules) used by the tools. |
| `constraints.py` | The tri-state scorer. `score()` returns a `Finding` with a verdict and a reason; `combine()` is strong-Kleene AND (any fail -> fail, else any unknown -> unknown, else pass). |
| `eligibility.py` | Collects a listing's rules from itself, its practices and its funding programmes, scores them, explains the result and lists the attributes that would resolve any unknowns. |
| `tools.py` | 23 read-only tools with argument validation (types, choices, ranges, lengths) and a grounding guard: a listing cannot be evaluated until the agent has read the rules it depends on. Bad calls come back as error observations, not exceptions. |
| `policy.py` | `RulePolicy`, a deterministic generator-based stand-in for the LLM, and `ScriptedPolicy` for simulating a misbehaving model in tests. No network. |
| `agent.py` | The loop: 14-step cap, trace, a final no-tools synthesis step, and an answer that reports listings it ran out of budget to assess. |
| `ingest.py` | Bulk load of listing documents on SQLite two ways: per-row (about 65 statements per document) and drop index -> multi-row `INSERT ... ON CONFLICT DO UPDATE` -> rebuild index (a handful of statements), all in one transaction. |
| `export_viz.py` | `grant-graph-export-viz`: writes the synthetic graph as compact typed arrays (positions, edges, edge relations, rules, listings, verdicts) plus recorded agent walks as typed event lists to `assets/animations/graph-agent-eligibility/explorer/`, for the cosmos.gl page `explorer.html`. Deterministic: same seed, same bytes. Re-run it after changing the generator, tools or policy. |
| `bench.py` | `grant-graph-bench`: graph size, generation time, agent walk time, per-tool latency and ingest at three sizes. |

## Benchmark

Measured on a macOS laptop (SQLite in-process, Python 3.13) with `uv run grant-graph-bench`.

- Graph: 19,200 listings, 1,143,274 nodes, 1,314,394 edges, generated in about 3.1 s (about 970 MB peak RSS).
- Agent walk over that graph: median about 83 ms (range about 20-156 ms over 20 runs).
- Ingest of 19,200 documents: per-row 53,752,062 statements and 235,001 ms; bulk 916 statements and 27,506 ms (5,000-row chunks, one run).
  At 20 and 2,000 documents the bulk path takes 8 and 19 statements.

In-process SQLite has no network round trip, so the time gap understates what you
would see against a database server. The SQLite index is a B-tree over a toy
locality-sensitive bucket that stands in for a pgvector HNSW index; the statement
sequence is the same.
