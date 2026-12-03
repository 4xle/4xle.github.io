# citeheal (example)

A small, from-scratch reference resolver whose parsers can be written by a language model. It is a generic reimplementation written to explain the technique, not a copy of any production tool.

The point is the trust boundary: **code written by a model is untrusted input.** It is accepted only after a static AST screen and a run in a fresh subprocess against blocks the model never saw.

Requires Python 3.10 or later. No runtime dependencies. Runs fully offline: the model is replayed from files in `fixtures/llm/`, and the network is a fake behind two interfaces.

## Run it

```bash
uv run citeheal demo --fixtures fixtures   # two passes over a recorded scenario
uv run pytest                              # tests (run serially)
```

## Resolution tiers

Each tier runs only if the one before it failed.

1. **Direct fetch** of a URL hint.
2. **Parse the reference block** to find the cited entry and fetch its URL. A registered parser is tried first. If none clears the coverage threshold, the healer asks the model for one. If that fails, the model extracts the entries directly (slower, no reuse).
3. **Web search** on the entry's title.
4. **Re-route** URLs that returned 404 or 410: the https form, then an archived copy.

## The healing loop

1. Prompt the model with the contract and the *visible* block(s) only.
2. `safety.check_source`: AST walk. Restricted imports (`re`, `typing`), no `eval`/`exec`/`open`/`compile`, no dunder names, attributes or strings, and a fixed `NAME` plus `parse(block)` contract.
3. `sandbox.SubprocessSandbox`: run `parse` in a fresh `python -I` child with an empty environment, a throwaway directory, a CPU limit and a wall-clock timeout.
4. The host validates every returned entry against the block and computes coverage itself. Every visible and held-out block must clear the threshold.
5. The accepted source is saved per source id. It is screened again and run in the sandbox each time it is reused.

## What the sandbox does and does not guarantee

It contains crashes and hangs and removes the easy routes to the environment. It is **not** a security boundary: same user, same machine, network and file access intact, no memory limit, and restricted builtins that CPython can be coaxed out of. Passing coverage shows the code runs and extracts something from most lines, not that it extracts the right thing. See `src/citeheal/sandbox.py`.

## Layout

| Path | Role |
| --- | --- |
| `interfaces.py` | `Fetcher`, `SearchClient`, `LLMClient` (ABCs) |
| `resolver.py` | the four tiers and the fall-through |
| `healer.py` | prompt, accept or reject, held-out split |
| `safety.py` | AST screen |
| `sandbox.py`, `_harness.py` | subprocess runner and the code that runs inside it |
| `contract.py` | entry validation and host-side coverage |
| `store.py`, `registry.py`, `generated.py` | persistence and reuse |
| `replay.py`, `fakes.py` | offline stand-ins |
| `fixtures/` | invented reference formats, recorded replies, fake network |

The recorded replies were written by hand to stand for model output. They were not captured from a real model.
