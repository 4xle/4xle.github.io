---
layout: deep-dive
title: "A resumable document-to-graph extraction pipeline: deep dive"
parent: doc-to-graph-pipeline
media: doc-to-graph-pipeline
---

{% include video.html name="internals" caption="Phase markers and resume, model swaps, two-pass memory, NUL handling and the ingest rules." alt="Animated diagram with panels for per-document phase markers, model loading by phase, a memory table, NUL stripping before hashing, and the ingest endpoint steps." %}

## Context and constraints

"The original" is a production pipeline that this design generalises. "This reimplementation" is the example code in this repo, written from scratch with synthetic data. I did not read or run the original's source while writing this page, so I make no claims about its internals. The design properties and the two failure stories come from the brief I worked from, not from source I checked; the example reproduces both stories, and its tests pin them down.

Every number below comes from the example run on a synthetic corpus ("example run, synthetic"). None is a production statistic.

The constraints that shaped the design:

- **Expensive, unreliable model calls.** A crash must not lose finished work, and repeated text must not be paid for twice.
- **Models are heavy to load.** Swapping per document would dominate the run.
- **Output must be checkable.** A fact without a quote that appears in the source is a claim nobody can verify.
- **Reruns must be safe.** The same input twice must give the same graph.

## Design decisions

### Phase-major order with per-document markers

The phases are `ingest`, `dedup`, `cluster`, `extract`, `anchor` and `load`. Each phase runs over every document that has not finished it, and writes a `phase_done(doc_id, phase)` marker in the same transaction as its output. A crash leaves each document finished or not started for a phase, never half-done.

That gives resume for free: pick the documents without the marker. `--force` clears markers in a range first. `--phase-range extract:load` runs a slice, and refuses to start if an earlier phase is missing, so a slice cannot silently run on empty input. Changing a document's text clears its downstream markers.

In the example, a crash injected at extractor call 300 leaves 299 representatives extracted and nothing loaded. A fresh run makes only the remaining 434 calls, and the final contents equal a clean run. A rerun after completion makes zero calls and loads zero models.

### Exact dedup, then a cluster barrier

Exact duplicates are found by SHA-256 of the cleaned text and never reach the extractor. In the example that removes 16 of 200 documents.

Clustering is different: it needs every section before it can assign any, so it is a barrier. The phase runs once over all canonical sections and writes the cluster table in a single transaction. If it fails midway, nothing is written and no marker is set, which a test confirms by making the embedder fail in the second pass.

One representative per cluster goes to the extractor, and its result is cached by a hash of the representative's text. The result is applied to every section in the cluster. When a new document arrives later, the barrier reruns, and only representatives with no cached result are extracted.

<div class="callout callout-note"><strong>What the barrier trades away</strong><p>A representative stands in for text it does not contain. In the example run the toy embedder merged some paragraphs that differ, and one fact out of 1,297 could not be anchored in its section and was skipped. Clustering saves calls; the anchor check is what keeps it honest.</p></div>

### Two passes, flat memory

The clusterer is a leader algorithm. Pass one streams sections in chunks, embeds each chunk, and either joins each vector to the nearest centroid above a similarity threshold or starts a new centroid. Pass two streams again to assign every section and pick representatives. Neither pass holds all embeddings, only the centroids and one chunk, so memory depends on the number of clusters and the chunk size, not the number of sections.

| Sections | Two-pass peak | Hold-all peak |
| --- | --- | --- |
| 2,000 | 620 KiB | 4.4 MiB |
| 8,000 | 609 KiB | 17.5 MiB |
| 32,000 | 609 KiB | 69.8 MiB |

*Example run, synthetic: `docgraph bench`, measured with `tracemalloc`.* The cost is a second embedding pass, so this trades CPU for memory.

### Model swap grouped by phase

Because work is phase-major, the embedder loads once for `cluster` and the extractor once for `extract`. The example's `Model` interface has `load` and `unload`, and the run report lists loads: embedder, then extractor, once each. The anchoring fallback model loads only when enabled.

### Mechanical anchoring, fallback off by default

For each fact the pipeline looks for the quote in the section text: first an exact match, then a match after collapsing whitespace, mapped back to original offsets. In the example run, 1,248 anchored exactly, 48 after whitespace collapse and 1 not at all. Unanchored facts are skipped at load rather than loaded without a span.

An abstract fallback can try something smarter, such as an LLM. It is off by default: a model asked to find a quote may produce a plausible location that is wrong, and then the span proves nothing. Tests check that the fallback is never called unless enabled.

### The ingest endpoint

The rules, in order:

1. **HMAC.** The signature covers `timestamp.body`. Missing, stale or wrong signatures get a 401 before anything is parsed.
2. **PII before vocabulary.** Facts matching PII patterns are quarantined, and only a fingerprint and a reason are stored. Running this before the vocabulary check means a PII-bearing fact cannot introduce a new term. (The example uses a minimal pattern set, not a real one.)
3. **Open-vocabulary additions under a lock.** A new predicate that passes a shape rule is added to the vocabulary. Eight concurrent requests that all introduce the same term add exactly one row.
4. **Atomic per-document replace.** A document's facts are deleted and reinserted in one transaction; a failure before commit leaves the old facts, and a later replace removes keys that no longer appear.
5. **Normalisation.** Unicode NFKC, collapsed whitespace and lower-cased predicates, so trivially different spellings are one fact.

### Failure stories

<div class="callout callout-story"><strong>The NUL bytes that split the hash from the database</strong><p>Some source text contained NUL bytes. If the hash is taken before they are stripped, the hash and the database insert disagree about what the text is: a NUL variant of a document escapes dedup, and the stored copy no longer matches its hash. The rule is to strip NULs first, then hash, so the hash always describes exactly what is stored. In the example, four documents are NUL variants of others. Because the hash is taken after cleaning they dedup correctly, and <code>verify_hashes()</code> returns nothing. A test also shows the naive hash does not match.</p></div>

<div class="callout callout-story"><strong>support_count summed, then inflated</strong><p>Each fact carries a <code>support_count</code>, the number of sections that evidence it. If the loader adds the new count to the stored one whenever a document is re-extracted, every rerun inflates the number. Merging with max makes the load idempotent: sending 3 twice stays 3, sending 2 after 3 stays 3, and sending 5 gives 5. Duplicates inside one payload also merge by max. A <code>--force</code> rerun of the load phase leaves the whole dump unchanged in the example.</p></div>

For the database side of loading graphs at volume, see [Bulk ingest around a vector index](../../graph-agent-eligibility/deep-dive/#bulk-ingest-around-a-vector-index) instead of repeating it here.

## Testing strategy

42 tests, run serially. The ones that matter most:

- **Resume after a crash:** inject a failure at extractor call 300, resume with a fresh extractor, compare the final dump to a clean run.
- **Idempotent rerun:** zero extractor calls, zero model loads, identical dump.
- **Barrier atomicity:** an embedder that fails in pass two leaves no cluster rows or markers.
- **Memory bound:** the two-pass peak is far below hold-all and does not grow with sections.
- **Anchoring:** exact, whitespace-collapsed, absent, and the fallback only when enabled.
- **NUL handling and max-versus-sum:** as in the two stories.
- **PII quarantine:** no `@` or phone-like text in the target, and no new vocabulary from a PII fact.
- **Atomic replace:** a failure in the before-commit hook rolls back to the old facts.

## Performance

Example run, synthetic: the full 200-document run makes 733 extractor calls instead of 1,014, about 28 per cent fewer. That saving is entirely a property of the synthetic corpus, which I planted boilerplate in, so I do not claim it predicts any real corpus. The stub extractor has no latency, so there is no wall-clock figure worth quoting.

## Limitations

- The embedder is a hashing-trick bag of words, not a learned model. Real embeddings would cluster better and over-merge less, and I have not tested them.
- The stub extractor and fallback say nothing about real LLM quality.
- The ingest service is in-process. There is no HTTP layer, so there are no network failure modes, timeouts or retries.
- The PII screen is a minimal pattern set for the example and is not a substitute for a reviewed one.
- SQLite is fine for this example and says nothing about concurrency at scale.
- Leader clustering is order-dependent: the same sections in a different order can give different clusters.

## What I'd do next

- Swap the stub for a real extractor and measure how often the anchor check rejects, to quantify what the barrier loses.
- Add a cheap verification step that samples cluster members against their representative's facts.
- Make the cluster step incremental, so a new document does not rerun the barrier over everything.
- Record per-phase timings, so the cost of each model load is visible rather than assumed.
