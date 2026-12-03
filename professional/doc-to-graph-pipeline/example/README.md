# docgraph (example)

A small, from-scratch, generic version of a resumable document-to-knowledge-graph
extraction pipeline. Everything here is synthetic: the corpus is generated, the
extractor is a deterministic stub behind an interface, the clustering is numpy, and the
target is SQLite. No real documents, prompts, vocabularies or services are involved.

Numbers quoted below are from one run of this example on a synthetic corpus
("example run, synthetic"). They illustrate behaviour; they are not production
statistics.

## Run it

```bash
uv run docgraph generate /tmp/dg/corpus           # 200 synthetic documents
uv run docgraph run --corpus /tmp/dg/corpus --work /tmp/dg/work.db --target /tmp/dg/target.db
uv run docgraph run --corpus /tmp/dg/corpus --work /tmp/dg/work.db --target /tmp/dg/target.db   # second run does nothing
uv run docgraph bench                              # two-pass versus hold-all memory
uv run pytest                                      # 42 tests, run serially
```

## Phases

Phase-major: each phase runs over every document that has not finished it, so a model is
loaded once per phase.

| Phase | What it does |
|---|---|
| `ingest` | read raw bytes, strip NUL, hash the cleaned text, split into sections |
| `dedup` | mark exact-hash duplicates; they never reach the extractor |
| `cluster` | barrier: streaming two-pass leader clustering over all canonical sections |
| `extract` | one extractor call per cluster representative, cached by representative hash |
| `anchor` | locate each quote in the section text mechanically (exact, then whitespace-collapsed) |
| `load` | sign and send to the ingest endpoint; atomic per-document replace |

Progress is a `phase_done(doc_id, phase)` marker written in the same transaction as the
phase's output, so a crash leaves each document either finished or not started for that phase.

## CLI options

- `--phase-range extract:load`, `:anchor`, `cluster`: run only that slice (blocked if an earlier phase is missing).
- `--force`: clear markers in the range first, then rerun it.
- `--llm-anchor`: enable the anchoring fallback. Off by default; the example fallback is a stub.

## Example run, synthetic

200 documents, 16 exact duplicates (12 copies plus 4 with NUL bytes inserted), 6 with
PII-like text. 184 canonical documents, 1,014 sections, 733 clusters, so 733 extractor calls
rather than 1,014. 1,297 facts anchored (1,248 exact, 48 after whitespace collapse, 1
unanchored and skipped); 1,290 loaded; 6 quarantined. A rerun does zero work.
`docgraph bench`: two-pass peak stays near 0.6 MiB from 2,000 to 32,000 sections while
hold-all grows from 4.4 to 69.8 MiB.

## Honest limits

- The embedder is a hashing-trick bag of words, not a learned model. Clustering is coarse
  and over-merges some different paragraphs; the anchor check is what catches that.
- The stub extractor and stub fallback stand in for LLM calls.
- The ingest "endpoint" is an in-process service with the same rules (HMAC, PII screen,
  vocabulary, lock, atomic replace); there is no HTTP server.
