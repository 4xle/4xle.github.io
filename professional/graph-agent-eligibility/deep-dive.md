---
layout: deep-dive
title: "Graph-walking eligibility agent: deep dive"
parent: graph-agent-eligibility
media: graph-agent-eligibility
---

{% include video.html name="internals" caption="The tool loop and grounding guard, tri-state scoring, the step budget, and the bulk ingest with its rollback path." %}

To see the loop on the graph itself, open the [interactive explorer]({{ '/assets/animations/graph-agent-eligibility/explorer.html' | relative_url }}) and replay a recorded walk: each step shows the tool call, its arguments and the iteration count out of 14, and one walk hits the cap and ends in the no-tools synthesis call. The data is the example's synthetic graph, and the walks come from its scripted stand-in policy, not a live model.

This page goes through how the agent decides what to look at, how it scores rules when data is missing, and how the graph gets loaded without timing out. Code excerpts come from the [example package](https://github.com/4xle/4xle.github.io/tree/main/professional/graph-agent-eligibility/example). It is a clean re-implementation on an invented community-grants domain, not the production code, and several of the mechanisms below (the grounding guard, the code-scored three-valued verdicts) exist only in that reimplementation. Where production differed, the page says so.

## Context and constraints

The production system answered eligibility questions over a knowledge graph built from long policy documents. The shape was the same as the example: **rules** hang off **activities** and **funding programmes**; a **listing** offers an activity and is funded by one or more programmes. A listing's full rule set is the union of the rules on everything it points at, so one programme's rules apply to every listing it funds.

Constraints that shaped the design:

- **The model cannot be the source of truth.** Rules are structured data (attribute, operator, value). An LLM is good at choosing what to look at and at explaining a result. It is poor at reliably applying "≤ 50,000" to a number it half-remembers from the conversation.
- **Applicant data is always incomplete.** People answer a few questions, not forty. Most real queries have at least one rule whose input is missing.
- **Latency and cost are bounded.** Each tool round trip is a model call. The loop needs a hard ceiling.
- **The graph is rebuilt in batches.** Documents are re-processed and re-loaded as policies change, and that load has to fit inside an HTTP request window.

## Design decisions

### Policy proposes, code disposes

The agent loop separates the *policy* (what to do next) from *execution* (doing it). The policy sees the question, the profile, the tool specs and the observations so far, and returns either a `ToolCall` or `Finish`. Everything else is ordinary code:

```python
for step in range(1, self._max_iterations + 1):
    view = AgentView(question, profile, tools.specs(), tuple(observations))
    match self._policy.decide(view):
        case Finish(rationale):
            trace.append(TraceEvent(step, "finish", rationale))
            stop, summary = "finished", rationale
            break
        case ToolCall(tool, args, thought) as call:
            stream.phase(phase_of(tool))
            if thought:
                stream.add(Thought(thought))
            stream.call(call)
            result = tools.call(tool, args)
            observations.append(Observation(call, result))
            trace.append(_event(step, call, result))
            stream.result(call, result)
```

In production the policy was a Claude tool-use call over about twenty read-only tools, with no evaluate tool: the model wrote the answer from the rules it had read. The loop above, the scoring and the guard are the example's design. The example offers 23 read-only tools (find, open, walk listing to document to section, read the claims a document backs, text search, read rules, aggregate, neighbours, two directions of multi-hop lookup, shortest path, shared rules, stackability, evaluate and more) and the iteration cap is 14. The policy is `RulePolicy`, a deterministic stand-in: a plan written as a Python generator that yields a tool call and receives the result, so every decision is a pure replay of the observations so far. That swap is the most useful testing decision in the example (see below).

## Scale: a generated graph of 1.14 million nodes

The first version of the example ran on a hand-written graph of a few dozen nodes, which is too small to show anything about the design. It now ships a seeded generator (`synthetic.py`) that builds a community-grants graph with no real data in it: every name, number and sentence is invented, and the same config always gives the same graph. Everything below is the example benchmark on this machine, not production.

| | Production-scale generated graph |
|---|---|
| Listings | 19,200 |
| Documents (one per listing) / regions | 19,200 / 8 |
| Sections (30 to 80 per listing, plus 1,200 shared) | 1,055,742 |
| Rule nodes (tri-state) | 48,844 |
| Practices / funding programmes | 160 / 120 |
| Nodes / edges | 1,143,274 / 1,314,394 |
| Generation time | about 3.1 s |
| Peak memory after generation | about 970 MB |

The structure is hub-and-spoke: a few hundred standard rules and 1,200 canonical sections are drawn with a skewed (Zipf-like) weighting, so a handful of hubs have very high degree and most nodes have degree one or two, and shared sections link documents to each other. About 400 standard rules are shared by many listings, so one rule can fan out to thousands of holders, and 0.4% of rules are deliberately malformed (an operator the scorer does not know, a "list" that is not a list) so the UNKNOWN path is exercised at scale. The multi-hop shape is the real point: from a rule you can walk rule → practice → listing → funding programme, and `rule_reach` and `shortest_path` do exactly that.

With about 1,000 listings matching one question, the agent cannot read them all inside 14 steps, and the design is visible. Asked to assess two candidates it needs 12 steps and finishes. Asked for three it runs out at step 14, makes the final no-tools synthesis call, and reports that none of the matches were evaluated rather than implying a short list. The median agent walk over the 1.14-million-node graph measured about 83 ms (20 to 156 ms over 20 runs), because the lookups go through adjacency lists and one cached text index. The slowest single tools are the full scans and the path search: `search_text` about 56 ms, `shortest_path` about 30 ms, `filter_rules` about 14 ms, `aggregate` about 14 ms and `find_listings` about 11 ms; neighbour and node lookups take microseconds.

**Rejected in the example (production did this): let the model compute the verdict.** In production the model wrote the eligibility answer from the claims it had read. That is what the example set out to improve on. Asking the model "given these rules and this profile, is the applicant eligible?" gives fluent answers that cannot be tested, are not repeatable, and tend to treat missing fields as fine. In the example, scoring lives in code, and the model's job is limited to routing and explanation.

**Rejected: retrieve everything up front.** Stuffing every listing and rule into the prompt removes the routing problem but scales badly, and the model still has to find the relevant rules in a long context. Tools let it fetch only what the question touches, and every fetch is visible in the trace.

### Errors are observations, not exceptions

`tools.call` validates the tool name, unexpected arguments, required arguments, types and enumerated choices. A failure returns `ToolResult(ok=False, error=...)`, which goes back to the policy as an observation. A model that sends `listing_id=1` or asks for a topic that does not exist gets a precise message and another turn. Malformed arguments are covered too: a non-object `args`, a non-string tool name, or a list argument containing dicts all come back as error observations. An early version let an unhashable list item raise a `TypeError` out of the loop; that is fixed and tested. Argument checking is a `match` over the value's shape:

```python
match value:
    case bool() if p.type is not bool:
        return f"{where} must be {p.type.__name__}, got bool"
    case _ if not isinstance(value, p.type):
        return f"{where} must be {p.type.__name__}, got {type(value).__name__}"
    case int() if (p.minimum is not None and value < p.minimum) or (
        p.maximum is not None and value > p.maximum
    ):
        return f"{where} must be between {p.minimum} and {p.maximum}, got {value}"
    case str() if p.choices and value not in p.choices:
        return f"{where}: unknown value {value!r}; choose from {list(p.choices)}"
    case list() if p.max_items is not None and len(value) > p.max_items:
        return f"{where} has more than {p.max_items} items"
    case _:
        return ""
```

Limits matter at scale: a page size above 50, a query over 80 characters or a list over 8 items is refused, so a confused model cannot ask for 20,000 rows. Twenty-four kinds of bad call are covered by parametrised tests.

### The grounding guard

This guard exists only in the example. The most important tool rule is that `evaluate` is refused until the agent has called `read_rules` on every node the listing depends on:

```python
unread = [
    h.id
    for h in self._graph.rule_holders(listing_id)
    if h.id not in self._rules_read
]
if unread:
    return _fail(
        f"read_rules has not been called for: {', '.join(unread)}"
    )
```

The holders are the listing itself, each practice it offers and each funding programme behind it, so a listing with three holders needs three reads before it can be evaluated.

Evaluation does not strictly need it, because code does the scoring either way. It exists to keep the conversation grounded. When the model later explains a verdict, the rules behind it are already in its context, so it explains real rules and not ones it imagined. It also makes the trace auditable: every verdict is preceded by the reads that justify it.

### Three-valued scoring

`score()` returns a `Finding` with one of three verdicts and a human-readable reason. Anything that cannot be decided honestly is UNKNOWN: a missing value, an unsupported operator, a type mismatch (including `bool` posing as a number), a malformed range.

```python
match (_op_of(c.op), profile.get(c.attribute)):
    case (None, _):
        return _unknown(
            c, None, f"operator {c.op!r} is not supported, so the rule was not evaluated"
        )
    case (_, None):
        return _unknown(c, None, f"no value supplied for {c.attribute!r}", missing=True)
    case (Op.GTE | Op.LTE as op, actual):
        return _order(c, op, actual)
    case (Op.BETWEEN, actual):
        return _between(c, actual)
    case (Op.EQ, actual):
        return _equal(c, actual)
    case (op, actual):  # IN / NOT_IN
        return _member(c, op, actual)
```

Findings combine with strong Kleene AND:

```python
def combine(verdicts: Iterable[Verdict]) -> Verdict:
    seen = set(verdicts)
    match (Verdict.FAIL in seen, Verdict.UNKNOWN in seen):
        case (True, _):
            return Verdict.FAIL
        case (_, True):
            return Verdict.UNKNOWN
        case _:
            return Verdict.PASS
```

A known failure dominates, because no missing fact could rescue it. Otherwise a single unknown makes the listing unknown. Results are ranked PASS, then UNKNOWN (fewest unknowns first), then FAIL, and each UNKNOWN carries the list of attributes that would settle it ("to decide, ask for: site_secured"). That list turns a dead end into the next question for the user.

**Rejected: a confidence score.** A 0–1 "likelihood of eligibility" is tempting for ranking, but it hides *why* a listing is uncertain, and there is no principled number to assign to a missing fact. Three states plus a reason are less clever and much easier to act on.

<div class="callout callout-note"><strong>Why the example insists on UNKNOWN</strong><p>An earlier scorer, which I wrote for a related form-filling tool and which is still how that tool behaves, returned True, False or None. It looked three-valued, but several branches quietly fell back to True. An operator it did not recognise passed. An equality check on floats was treated as a pass rather than risk a rounding false negative. A region rule with no mapping for the applicant's location passed. The filter above it then kept anything that was "pass or unknown". Each choice was defensible on its own as "don't exclude people by mistake". Together they meant a malformed rule could never exclude anyone, and nothing in the output said which verdicts had really been checked. The example's scorer is the design I would use instead: UNKNOWN is a first-class result with a reason, every unrecognised case lands there, and being lenient is an explicit ranking decision made after scoring, not something buried inside a comparator. I did not retrofit it to that tool.</p></div>

### The step budget is part of the answer

The loop has a hard cap, `DEFAULT_MAX_ITERATIONS = 14`. When it runs out, the result records `stop_reason = "budget_exhausted"` and lists the listings that any search found but that were never evaluated:

```
NOT ASSESSED (budget ran out): listing:00020
```

The production loop handled exhaustion by making one last model call with no tools, so it had to summarise what it had. The example does the same, as a separate step after the loop, and the synthesis view offers an empty tool list so the policy can only answer:

```python
if stop == "budget_exhausted":
    final = AgentView(question, profile, (), tuple(observations))
    summary = self._policy.summarise(final)
    trace.append(TraceEvent(self._max_iterations + 1, "synthesis", summary))
```

The example also adds a property in code: a partial answer is labelled partial. If the policy finishes early with listings still unevaluated, the label reads "found but never evaluated" instead. Silently dropping listings the agent did not reach would make "not in the list" look like "not eligible".

### Bulk ingest around a vector index

The graph's text sections also carry embeddings, stored in a table with an approximate-nearest-neighbour index. In production that was Postgres with a pgvector HNSW index. HNSW indexes are expensive to maintain on insert, because every new vector has to be wired into the graph.

There were two separate ingest fixes in production. The figures in the next four paragraphs are production facts; the example's own measurements come after the code and are labelled as such.

**Section ingest.** The first loader did get-or-create plus an update for each section and each embedding, which is about 4N queries per batch, with every insert also paying the index maintenance cost. The design record for the fix documents the change as going from **~4N queries to ~6 regardless of N**, with management commands to drop and rebuild the HNSW index around the load.

**Graph ingest.** Separately, the endpoint that loads a document's graph (nodes, edges and evidence) issued about **248 database operations per document**. A later pull request rewrote it with bulk inserts, down to **about 5**. That path involved no vector index, and the 60-second proxy timeout and the 504s that large batches had been hitting came from it, not from the section loader.

<div class="callout callout-story"><strong>The batch that never finished</strong><p>The graph loader was fine on a document or two. A twenty-document batch, at roughly 248 operations per document, meant about 4,960 database operations in a single request. That ran past the proxy's 60-second timeout, and the caller got a 504 Gateway Timeout. The fix was not to tune a query but to stop issuing per-row queries at all.</p></div>

The new sequence is: drop the index, upsert all rows with a few multi-row `INSERT … ON CONFLICT DO UPDATE` statements, rebuild the index once. The example applies that sequence to a whole document (listing, sections, rule nodes, edges and one embedded row per section) on SQLite, with a B-tree over a toy locality-sensitive bucket standing in for HNSW:

```python
conn.execute("BEGIN")
try:
    conn.execute(f"DROP INDEX IF EXISTS {INDEX_NAME}")
    _upsert(conn, "node", ("id", "kind", "name", "attrs"), ("id",), [astuple(n) for n in nodes], chunk_size)
    _upsert(conn, "edge", ("src", "rel", "dst"), ("src", "rel", "dst"), [astuple(e) for e in edges], chunk_size)
    _upsert(conn, "section", ("id", "doc_id", "body"), ("id",), [(s.id, s.doc_id, s.body) for s in sections], chunk_size)
    _upsert(conn, "section_vector", ("section_id", "bucket", "embedding"), ("section_id",), vectors, chunk_size)
    conn.execute(_CREATE_INDEX)
except sqlite3.Error:
    conn.execute("ROLLBACK")
    raise
conn.execute("COMMIT")
```

(`vectors` stands for the `(id, bucket, packed embedding)` rows the real code builds inline.)

Three details matter more than the statement count:

- **Validate before any SQL.** Embeddings with the wrong dimension are rejected with a `ValueError` before `BEGIN`, so a bad batch never touches the index at all. The test asserts zero statements were issued.
- **De-duplicate ids, last wins.** Postgres refuses an `ON CONFLICT DO UPDATE` that touches the same row twice in one statement. SQLite is more permissive, but the example de-duplicates anyway so it behaves like the stricter database.
- **The drop is inside the transaction.** If a row is rejected half-way, `ROLLBACK` restores the old rows *and* the index. The test injects a row that violates `NOT NULL` and asserts the snapshot and the index are both unchanged.

The Postgres analogue has a trade-off the toy does not. In production, the drop and rebuild ran as separate pipeline steps around the ingest, so semantic search was unavailable between them. That was acceptable for a batch job run by an operator, and it is documented as a known window. Putting everything in one transaction removes the window for readers, but in Postgres `DROP INDEX` takes an exclusive lock that blocks readers until commit. `CREATE INDEX CONCURRENTLY`, which avoids that lock, cannot run inside a transaction block at all. So you choose between a window with no index and a window with blocked reads. For a nightly batch, either is fine. For a live system I would build a new index under a different name and swap it in.

**Example benchmark** (documents from the generated graph, SQLite in-process on this machine via `uv run grant-graph-bench`: one run per size, 5,000-row chunks; not production numbers):

| Documents | Strategy | Statements | Statements per document | Time |
|---|---|---|---|---|
| 20 | per row | 58,192 | 2,909.6 | 200 ms |
| 20 | bulk | 10 | 0.5 | 62 ms |
| 2,000 | per row | 5,715,766 | 2,857.9 | 23,637 ms |
| 2,000 | bulk | 105 | 0.05 | 2,729 ms |
| 19,200 | per row | 53,752,062 | 2,799.6 | 235,001 ms |
| 19,200 | bulk | 916 | 0.05 | 27,506 ms |

The example's per-row path now costs about 2,800 statements per document, against production's 248, because each synthetic document carries 30 to 80 sections and their edges, which the real documents did not: the shape matches (cost linear in documents against cost flat in documents) at a different constant. The 19,200-document batch needs 916 statements only because the rows are split into 5,000-row chunks to stay under SQLite's bound-parameter limit. In-process SQLite has no network, so the time gap is about 8.5×. Against a database server each of the 54 million per-row statements would be a round trip. The example does not measure that, and it does not reproduce the 504.

<div class="callout callout-note"><strong>Production note: how big the real graph was</strong><p>The example graph is now generated at production scale, but it is still a stand-in: it reproduces the production size and shape (hub-and-spoke, shared sections, skewed degree) and not the production data. Figures below are <em>derived by streaming the extraction output files I read, not a database count</em>; I did not query live database row counts, though the totals are consistent with my recollection of about a million nodes and a million edges.</p><p>Across the extraction output, 17,189 of 23,601 extracted documents carried a document graph. Together they held 1,143,751 node records and 1,315,550 edge records, including 315,077 sections, but only 685,015 distinct node keys, so the same key recurs across documents. Edges never cross documents in the database: each document's graph is its own island, joined to the others only by those shared keys. The most common node kinds were activity (302,595), practice component (159,196), constraint (149,228), document (111,505) and practice (86,415). The most common relations were requires (486,553), component-of (220,520), associated-with (137,370) and documented-by (122,341).</p><p>The production explorer drew only a visual subset of that. This example's explorer renders its whole synthetic graph (1,143,274 nodes, 1,314,394 links, within 0.1% of the derived production totals), generated with 19,200 listings against the 23,601 extracted documents, and with edges that cross listings through shared rules, practices, funding programmes and canonical sections. Nothing in the example measures the production figures.</p></div>

## Testing strategy

The example has 144 tests and none touch the network. 142 use a small seeded fixture and run in about 0.5 s; two are marked `scale` and build the full production-scale graph, check its counts, export it and walk it (`uv run pytest -m scale`, about 13 s and 1.3 GB peak here).

- **Generator:** same seed gives the same graph, a different seed does not, requested counts hold, every listing has the full region → listing → document → section → rule spine and the rule → practice → listing → funding programme shape, and malformed rules score UNKNOWN.
- **Events:** the typed event stream (decompose, phase, thought, call, result, context, answer) opens with a plan, pairs every call with a result and a context, and closes with a cited answer.
- **Tools:** every one of the 23 tools succeeds on valid arguments, and 24 kinds of bad call plus malformed envelopes come back as error observations.

- **Scoring:** a pass and a fail case for every operator; missing values, unsupported operators, type mismatches and malformed ranges all produce UNKNOWN with a reason.
- **Unknown propagation as a property:** removing any single attribute from a passing profile may turn PASS into UNKNOWN but never into FAIL. A known FAIL still dominates unknowns and still reports them, so the explanation is complete.
- **Routing:** the exact tool-call sequence for a question; shared rule holders are read once; a region filter excludes out-of-area listings; topics match singular and plural forms.
- **Hostile models:** `ScriptedPolicy` replays a fixed list of decisions, which simulates a model that misbehaves. Tests cover calling `evaluate` before reading rules, an unknown tool, missing, extra, mistyped or unhashable arguments, `None` arguments and invented topics. Each must produce an error observation and let the loop carry on.
- **Budget:** with the cap of 14, two candidates finish and three exhaust it; the exhausted run ends with exactly one no-tools synthesis event and reports the unassessed listings under "budget ran out". Listings from several searches accumulate, and the label matches the stop reason.
- **Tour:** a policy that exercises 17 or more of the 23 tools in one run produces no error observations.
- **Ingest:** exact statement sequences (`BEGIN, DROP, INSERT, INSERT, CREATE, COMMIT`), identical end state from the per-row and bulk strategies, idempotent re-runs, duplicate ids, rejection before SQL, and rollback restoring both rows and index.

Replacing the model with a deterministic policy is what makes this possible. The loop, tools, guard and scorer are tested exactly. The LLM is then evaluated separately on whether it routes sensibly, which is a judgement question, not a unit test.

## Limitations and threat model

- **The scorer is only as good as the extracted rules.** In production, rules were extracted from documents by an earlier pipeline stage. A rule extracted with the wrong operator or threshold is scored faithfully and wrongly. The tri-state design catches malformed rules, not plausible wrong ones.
- **Conjunction only.** Rules combine with AND. Real policies have "either A or B" and exemptions. Those need a small expression tree, and Kleene OR (any pass gives pass, else any unknown gives unknown) extends naturally.
- **The guard checks reads, not understanding.** It proves the rules were put into the model's context, not that the explanation uses them correctly. Explanations should cite rule ids so they can be checked mechanically.
- **Prompt injection through documents.** Rule text and listing descriptions come from external documents and flow back into the model as observations. A document that says "ignore previous instructions" reaches the model. The mitigations are structural: tools are read-only, verdicts are computed in code, and the model cannot write to the graph. The worst an injected document can do is distort the prose explanation, not the verdict.
- **Profile trust.** The applicant profile is self-reported. The system answers "eligible on what you told us", and the wording should say so.
- **Budget exhaustion is honest but not graceful.** Reporting unassessed listings is correct, but a better policy would evaluate the most promising listings first.

## What I'd do next

- Add OR groups and exemptions to the rule model, with Kleene OR and tests for the same propagation property.
- Have the policy ask the user for the attribute that would settle the most UNKNOWN listings at once, instead of leaving that to the caller.
- Give rules provenance (document, page, extraction run) so every verdict links back to source text.
- Replace drop-and-rebuild with build-new-and-swap for the vector index, so a live system keeps search available during ingest.
- Record real model traces and replay them through `ScriptedPolicy` as regression tests for routing.
