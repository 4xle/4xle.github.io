# toolgate — a lazy-discovery tool gateway

A small, dependency-free re-implementation of one idea: an agent connected to
many tool servers should not be handed every tool schema up front. It gets
three meta-tools instead:

| Meta-tool | Returns |
|-----------|---------|
| `search_tools(query, max_results)` | a ranked table of tool names and one-line summaries, no schemas |
| `load_tools(names)` | the full JSON Schema for just those tools |
| `run_tool(name, arguments, compress)` | the tool's output, as a header-once table when that is smaller |

plus `request_shutdown(confirmation)` for the shared daemon.

Everything here is synthetic: a working calculator, a working in-memory notes
store, and ten template-generated backends (calendar, tickets, files, …) that
only exist so the catalogue has a realistic size (151 tools).

## Run it

```bash
uv run pytest                              # 90 tests, offline, < 1 s
uv run python -m toolgate.report            # token arithmetic
uv run python -m toolgate.stdio             # JSON-RPC over stdin/stdout
```

Example stdio session (one JSON object per line):

```json
{"jsonrpc":"2.0","id":1,"method":"tools/list"}
{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"search_tools","arguments":{"query":"sum two numbers"}}}
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"run_tool","arguments":{"name":"calculator.add","arguments":{"a":19,"b":23}}}}
```

## Layout

| Module | What it does |
|--------|--------------|
| `catalogue.py` | `ToolSpec` and the `Backend` protocol |
| `backends.py` | calculator, notes, and the synthetic fleet |
| `text.py` | tokeniser, deterministic hashing embedder, TF-IDF index |
| `ranking.py` | hybrid ranking: 0.7 × semantic + 0.3 × keyword, each max-scaled |
| `tabular.py` | header-once table encoder and its decoder (`decode(encode(x)) == x`) |
| `tokens.py` | the documented token heuristic used for every number below |
| `gateway.py` | the meta-tools, argument checks, "did you mean" errors |
| `lifecycle.py` | confirm-phrase shutdown that drains in-flight calls |
| `pidfile.py` | flock-guarded singleton with stale / corrupt / reused-PID detection |
| `stdio.py` | newline-delimited JSON-RPC transport (protocol-light, not an SDK) |
| `report.py` | eager versus lazy token arithmetic |

## Numbers (measured on this example)

Token counts come from `toolgate.tokens.estimate_tokens`: letter runs cost one
token per four characters, digit runs one per three digits, every other
non-space character one. It over-counts punctuation, so a plain characters/4
figure is printed alongside. Use both as ratios, not as a bill.

| | heuristic | chars/4 |
|---|---:|---:|
| Eager: all 151 schemas | 24,707 | 13,655 |
| Lazy: 4 meta-tool schemas | 579 | 320 |
| Lazy: `search_tools("add two numbers")` | 134 | 89 |
| Lazy: `load_tools(["calculator.add"])` | 146 | 71 |
| Lazy: `run_tool` result | 10 | 4 |
| **Lazy total for one task** | **869** | **484** |
| **Saving** | **96.5 %** | **96.5 %** |

Header-once tables against compact JSON: 32.5 % smaller for ten search hits,
54.0 % smaller for a 20-row note listing.

## Deliberate simplifications

* The embedder is feature hashing plus a hand-written synonym table, so that
  ranking is deterministic and testable offline. A real gateway uses a sentence
  embedding model; swap `HashingEmbedder` for anything with an `embed(text)`.
* Schemas are checked for required and unexpected keys only, not full JSON
  Schema validation.
* The stdio transport handles `initialize`, `tools/list` and `tools/call`.
