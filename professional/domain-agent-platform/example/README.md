# domain-agent-platform (example)

A small, runnable, from-scratch sketch of the harness around a domain-expert chat agent. The model and the judge are deterministic stubs and the domain is a toy (beekeeping), so every number printed here is an **example run, stub judge, not a benchmark**.

No dependencies beyond the standard library. Python 3.10 or later.

## Run it

```bash
uv sync
uv run pytest

uv run domainagent chat "What is the status of hive h1?" --session /tmp/demo/c1.jsonl
uv run domainagent run --name base --agent plain --suite boundary
uv run domainagent set-baseline --name base
uv run domainagent run --name again --agent plain --suite boundary
uv run domainagent check-regression --name again    # exit 0 ok, 1 regression, 2 error
uv run domainagent ab                               # plain vs hints vs degraded
uv run domainagent replay-extract --session /tmp/demo/c1.jsonl --out /tmp/demo/fixture.json
uv run domainagent replay-run --fixture /tmp/demo/fixture.json --db /tmp/demo/dev.db
```

## What is in `src/domainagent`

| Module | Piece |
| --- | --- |
| `tools.py` | Tool schemas, a strict backend (400 on bad arguments), `ToolPolicy` with `allowed` versus `disallowed` semantics |
| `hidden.py` | Hidden-parameter proxy: hide from the schema, inject from request context |
| `audience.py` | One backend, two audience profiles (internal and external) |
| `runner.py`, `session.py` | Tool loop over an `LLM` protocol, JSONL session capture |
| `evals.py`, `store.py`, `ab.py` | Boundary evaluator, judge verdict scores, baselines, 10% regression gate, A/B and ablation |
| `tracing.py` | Thumbs feedback as trace scores, failure metrics that ignore orphan traces |
| `scrub.py`, `upsert.py`, `replay_mode.py`, `replay.py` | Deterministic pseudonyms, idempotent upsert with a stage guard, side-effect suppression, per-turn diff |
| `toy.py` | The toy domain, a scripted model and a small case suite |

## Things worth knowing

- `allowed` is a pre-approval list, not a restriction. Only `disallowed` denies, and it always wins. To restrict, deny the complement (`ToolPolicy.restricted_to`).
- The external audience cannot set identity arguments, and cannot call engineer-only tools. Tests in `tests/test_hidden.py` and `tests/test_audience.py` pin both.
- `REPLAY_MODE` is read at call time and only the exact string `1` enables it.
- The "hints" ablation scores the same as the plain agent on this suite. The harness reports that as no measurable effect rather than hiding it.
