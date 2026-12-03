---
layout: project
title: "Graph-walking eligibility agent"
track: "AI systems"
summary: "An LLM agent that walks a graph of linked rules to answer 'what can I apply for?', scoring every rule pass, fail or unknown instead of guessing."
tags: [python, llm-agents, tool-use, knowledge-graphs, sqlite, postgres, testing]
role: "Designed and built"
order: 2
media: graph-agent-eligibility
---

{% include video.html name="overview" caption="An agent follows links from a question to the rules that decide it, then reports a verdict and a reason for each rule." %}

**[Explore the graph interactively]({{ '/assets/animations/graph-agent-eligibility/explorer.html' | relative_url }})**: all 1,143,274 nodes of the example's synthetic graph, drawn with GPU-accelerated [cosmos.gl](https://cosmos.gl/), with recorded agent walks you can replay step by step. It needs a browser with WebGL 2, downloads about 7 MB (gzip, streamed with a progress bar), and every name, rule and number in it is invented.

## The problem

"Which funding could we apply for?" sounds like a search query, but the answer is spread across a graph. A grant listing points to the activity it pays for and to one or more funding programmes, and each of those carries its own rules: minimum volunteers, a budget cap, a region, a required policy. Answering honestly means collecting every rule a listing depends on and checking each against what you know about the applicant.

Handed to a language model naively, this goes wrong in two ways. It answers from whatever text it retrieved rather than the rules that apply. And when a fact is missing, it fills the gap with a confident guess. A wrong "you're eligible" costs someone a wasted application. A wrong "you're not" hides money they could have had.

## What I built

Two things, and it matters which is which.

**In production** I designed and built a tool-using agent that walks a typed graph of policy documents. The model chooses which of about twenty read-only tools to call next, under a hard iteration cap, and when the cap is hit it makes one last call with no tools so it must summarise what it has. The model then writes the eligibility answer from the rules it has read. I also built the batch pipeline that loads that graph and made it fit inside a request window.

**In the example in this repo** I re-implemented the pattern from scratch on an invented community-grants domain. A seeded generator builds a graph that runs from region to listing to application document to section to rule: 19,200 listings, 19,200 documents, about 1.06 million sections and 49,000 rule nodes (1,143,274 nodes and 1,314,394 edges in all, matching the production scale, no real data). The agent walks it with 23 read-only tools under a 14-step cap, and every walk is recorded as a typed event stream that the browser explorer replays. It has 144 offline tests, and I tightened the design in ways production does not have. These are the example's design, not shipped behaviour:

- deterministic code scores every rule **pass**, **fail** or **unknown**, and unknowns are never counted as passes, so the model never computes a verdict;
- a grounding guard refuses to evaluate a listing until the agent has read the rules it depends on;
- a partial answer lists the listings that were found but not evaluated, and says which fact would settle each unknown.

The [example](https://github.com/4xle/4xle.github.io/tree/main/professional/graph-agent-eligibility/example) is the version to read if you want to see the scoring.

<div class="callout callout-note"><strong>Production note: how big the real graph was</strong><p>The example graph is now generated at production scale, but it is still a stand-in: it reproduces the production size and shape and not the production data. Figures below are <em>derived by streaming the extraction output files I read, not a database count</em>; I did not query live database row counts, though the totals are consistent with my recollection of about a million nodes and a million edges.</p><p>Across the extraction output, 17,189 of 23,601 extracted documents carried a document graph. Together they held 1,143,751 node records and 1,315,550 edge records, including 315,077 sections, but only 685,015 distinct node keys, so the same key recurs across documents. Edges never cross documents in the database: each document's graph is its own island, joined to the others only by those shared keys. The most common node kinds were activity (302,595), practice component (159,196), constraint (149,228), document (111,505) and practice (86,415). The most common relations were requires (486,553), component-of (220,520), associated-with (137,370) and documented-by (122,341).</p><p>The production explorer drew only a visual subset of that. This example's explorer renders its whole synthetic graph (170,751 nodes, 330,608 links), generated at the same scale (1,143,274 nodes, 1,314,394 links), with edges that cross listings through shared rules, practices, funding programmes and canonical sections. Nothing in the example measures the production figures.</p></div>

## How the example works

1. A question and an applicant profile go in; the policy (an LLM in production, a deterministic stand-in in the example) picks a tool call.
2. Twenty-three read-only tools: find and open listings, walk listing to document to section, read the claims a document backs, search text, read the rules on a node, aggregate, follow links in either direction, trace a rule through practices and listings to funding programmes, find the shortest path between two nodes, compare shared rules, and evaluate a listing.
3. Bad arguments, including malformed ones, come back as error observations so a model can correct itself, rather than raising out of the loop.
4. The grounding guard refuses to evaluate a listing until the agent has read the rules of everything that listing depends on.
5. Each rule is scored three ways and combined with strong Kleene AND: any fail gives fail, else any unknown gives unknown, else pass.
6. A hard cap of 14 steps stops the loop, then one final call with no tools offered forces a summary. Listings found but never evaluated are reported as such, not silently dropped.
7. Ingest runs drop index, multi-row `INSERT ... ON CONFLICT`, rebuild index inside one transaction, so a failure rolls back the drop too.

## Outcome

Two separate ingest changes shipped in production, each with its own numbers.

- **Section ingest** (text sections and their embeddings, behind a vector index). The design record documents a move from about 4N queries per batch to about 6 regardless of size, plus management commands to drop and rebuild the index around a load.
- **Graph ingest** (nodes, edges and evidence for each document). A later pull request rewrote this path with bulk inserts and cut database operations from roughly 248 per document to about 5, which ended the gateway timeouts that large batches had been hitting. No vector index was involved.

The example reproduces the shape of these on SQLite, and nothing here measures the production figures. **Example benchmark** (synthetic graph, SQLite in-process, this machine, `uv run grant-graph-bench`): ingesting 19,200 listing documents took about 53.8 million statements and 235 s row by row, against 916 statements and 27.5 s in bulk. The example's per-row path costs about 2,800 statements per document, not production's 248, so the example matches the shape and not the constant. On the same machine, generating the 1.14-million-node graph took about 3.1 s (about 970 MB peak) and a full agent walk over it took a median of about 83 ms.

The behavioural result belongs to the example. With a profile that omits a fact, it answers "unknown, and here is the fact I need" instead of guessing, and it can show the rule and the source behind every verdict.

## Skills demonstrated

- Designing LLM tool-use loops with step budgets and a final no-tools synthesis step, plus validation and grounding checks in the example
- Generating deterministic synthetic data at scale (1.14 million nodes) to test an agent honestly
- Three-valued logic for decisions made on incomplete data
- Graph data modelling for rules that are inherited from several parents
- Bulk-load design for databases with vector indexes, including failure atomicity
- Testing agents deterministically by replacing the model with scripted policies

[Read the deep dive →](deep-dive/) · [Example code](https://github.com/4xle/4xle.github.io/tree/main/professional/graph-agent-eligibility/example)
