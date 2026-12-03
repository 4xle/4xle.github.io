---
layout: project
title: "A resumable document-to-graph extraction pipeline"
track: "AI systems"
summary: "A resumable pipeline that dedups documents, clusters sections so an LLM sees one representative each, and loads facts through a signed, PII-screened endpoint."
tags: [python, llm, knowledge-graph, data-pipelines, sqlite, testing]
role: "Designed and built"
order: 10
media: doc-to-graph-pipeline
---

{% include video.html name="overview" caption="Dedup, a cluster barrier, one extractor call per representative, then a signed ingest." alt="Animated diagram of five stages: corpus, exact dedup, cluster barrier, extract, ingest, with counters from an example run on synthetic documents." %}

## The problem

Extracting a knowledge graph from a large document set with an LLM is slow, costly and interrupted by failures. Documents repeat: boilerplate, copies, near-copies. Paying for the same paragraph a thousand times is waste, and a pipeline that restarts from zero after a crash at hour three is worse. The output also has to be trustworthy: facts need a quote that really appears in the source, personal data must not reach the graph, and re-running the load must not inflate counts.

## What I built

A phase-based pipeline with these properties. Where a behaviour is a design choice rather than something I measured, I say so.

1. **Exact dedup, then a cluster barrier.** Documents are hashed after cleaning, and exact duplicates stop there. A barrier phase then clusters all remaining sections with a streaming two-pass algorithm, so memory stays flat as the corpus grows, and the LLM sees one representative per cluster.
2. **Per-document phase markers.** Each document records which phases it has finished. A crash resumes where it stopped, `--force` reruns a phase, and a phase range runs a slice.
3. **Model swap grouped by phase.** Work is phase-major, so each model is loaded once rather than once per document.
4. **Mechanical span anchoring.** Every extracted quote is located in the source text by string matching. An LLM fallback exists but is off by default.
5. **An ingest endpoint with rules.** HMAC-signed requests, a PII filter that runs before the vocabulary check, open-vocabulary additions under a lock, an atomic per-document replace, and normalisation of terms.

## The reimplementation in this repo

This is an abstract, from-scratch version written for the portfolio. It shares the design, not the code, and none of the original's documents, prompts, vocabularies or services. I did not read the original's source for this page, so nothing here is marked as read from production.

- A synthetic corpus of 200 documents with planted boilerplate, exact copies, copies with NUL bytes, and PII-like text on reserved example domains and numbers.
- A deterministic stub extractor behind an abstract interface, so an LLM could be swapped in.
- A hashing-trick embedder, numpy clustering and SQLite for both working state and the target.
- An in-process ingest service with the same rules as the endpoint; there is no HTTP server.

## Outcome

All figures are from one run of the example on synthetic data ("example run, synthetic"), not production statistics.

- 200 documents contained 16 exact duplicates (12 copies and 4 that differ only by NUL bytes). The remaining 184 had 1,014 sections, which formed 733 clusters, so the extractor ran 733 times rather than 1,014.
- 1,290 facts were loaded, 6 were quarantined as PII, and a rerun did no work at all.
- Peak memory of the two-pass clusterer stayed near 0.6 MiB from 2,000 to 32,000 sections, while holding every embedding grew from 4.4 to 69.8 MiB.
- 42 tests pass, including resume after a simulated crash, idempotent rerun, the memory bound, span anchoring, NUL handling, max-versus-sum merging and PII quarantine.

The example is honest about a weakness: the toy embedder merges some paragraphs that differ. Representatives then stand in for text they do not cover, which is why the anchor check exists.

## Skills demonstrated

- Designing resumable, idempotent batch pipelines with explicit state
- Streaming algorithms with a measured memory bound
- Cost control for LLM extraction without losing traceability to source text
- Endpoint design: request signing, PII screening, locking and atomic writes
- Tests for failure modes, not only the happy path

## Links

- [Deep dive: phases, failure stories and limits](deep-dive/)
- [Bulk ingest around a vector index](../graph-agent-eligibility/deep-dive/#bulk-ingest-around-a-vector-index), the database side of loading graphs at volume
- [Example code on GitHub](https://github.com/4xle/4xle.github.io/tree/main/professional/doc-to-graph-pipeline/example)
