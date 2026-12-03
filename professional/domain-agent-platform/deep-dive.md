---
layout: deep-dive
title: "A domain-expert agent platform and its harness: deep dive"
parent: domain-agent-platform
media: domain-agent-platform
---

{% include video.html name="internals" caption="The hidden-parameter merge, the two audience profiles and the replay path, step by step." alt="Animated walkthrough of tool arguments merging with injected identity, two audience profiles over one backend, and a scrubbed conversation replay" %}

## Context and constraints

**"The original"** is a private system that I read, in source and history, to write this page. I did not run it, so every claim about its behaviour is labelled *read, not run*. **"This reimplementation"** is the example in this repo, written from scratch on a toy beekeeping domain. It keeps the ideas and none of the code, names or data.

Constraints that shaped the design:

- **The model is untrusted input.** Whatever it emits as a tool argument is a request, not a fact.
- **Real conversations are the best test data and the most sensitive.** Replay has to be possible without personal data reaching a dev database or a side effect firing twice.
- **Numbers must be reproducible.** An eval that cannot be re-run deterministically cannot gate a build. The example's judge is a stub for that reason, and its scores are an *example run, stub judge, not a benchmark*.

Related work is covered elsewhere and not repeated here: [llm-provider-failover]({{ '/professional/llm-provider-failover/' | relative_url }}), [mcp-search-gateway]({{ '/professional/mcp-search-gateway/' | relative_url }}), [agent-secret-guard]({{ '/professional/agent-secret-guard/' | relative_url }}) and [graph-agent-eligibility]({{ '/professional/graph-agent-eligibility/' | relative_url }}).

## The agent runner

The runner is deliberately small: an `LLM` protocol (`next_step(messages, tools)`), a loop capped at a fixed number of steps, and a `SessionRecorder` that appends one JSON line per event (`user`, `tool_call`, `tool_result`, `assistant`) with a sequence number and a turn index. The original calls the vendor SDK directly, with one module per concern (read, not run). The protocol is what makes the rest testable: tests inject a scripted model and never touch a network.

Session JSONL is the seam for everything later. The same file feeds replay, and it is the record to open when a customer reports a bad answer.

## Hidden parameters

Some arguments must not be the model's to choose: which tenant a request belongs to, or a safety default such as "leave out internal notes". The proxy:

1. removes hidden names from the schema the model sees;
2. merges three layers in a fixed order, later winning: static defaults, then the model's arguments (with `None` dropped and hidden names stripped), then values resolved from request context;
3. injects only into parameters the tool actually declares.

<div class="callout callout-story"><strong>Three bugs and an incident</strong><p>As I read the original's history (read, not run), the proxy was fixed three times. First, it injected the hidden argument into every endpoint, so endpoints that did not declare it answered 400: injection must be scoped to the tool's own schema. Second, static defaults for hidden parameters were dropped, because the default step ran only over visible parameters. Third, the model could still pass a hidden parameter and have it honoured, because the merge did not strip hidden names from the model's input. A related incident: a bulky-field safety default had been made overridable, set to false, and a response overflowed. The reimplementation has one named regression test per bug in <code>tests/test_hidden.py</code>.</p></div>

Two details are easy to get wrong. `None` means "not provided" but `False` is a real value, so the filter is `is not None`, not truthiness. And with no request context bound, a required hidden argument is reported as missing; it is never guessed.

## Allowed versus disallowed

This is the part of tool permissions most often misread, and the semantics below come from my reading of the SDK's documentation, not from running it:

- `allowed` is a **pre-approval** list. A match skips a prompt. It is **not** a restriction.
- `disallowed` is a **hard deny**. It always wins, and a denied tool is also hidden from the model.
- In a headless, permissive mode, a tool in neither list is allowed. So an empty or partial `allowed` list restricts nothing.
- The way to really restrict is to deny the complement: `ToolPolicy.restricted_to(universe)`.

The example pins each point in `tests/test_policy.py`, including that `allowed=("a",)` still permits `b`.

## Reusing an internal tool server for the customer-facing agent

The original ran one tool surface for two audiences (read, not run). Engineers and internal agents used an internal mode that exposed registry-defined tools against the data store directly, unscoped. The customer-facing agent used the same gateway library in its customer mode: tools generated from the application's API description, filtered by route, with the caller's own credential forwarded and the identity parameter hidden and injected from request context. The user-facing runner pre-approved the server's tools by pattern and put the built-in shell and file tools on its deny list.

The principle, which the example demonstrates in `audience.py`, is **one source of truth for tool definitions, many audience profiles**:

| Concern | Internal profile | External profile |
| --- | --- | --- |
| Tools listed | All, including engineer-only | Engineer-only tools denied and hidden |
| Identity arguments | Supplied by the caller | Hidden; injected from the authenticated request |
| Safety flags | Caller may set | Hidden; fixed server-side |
| Side effects | As designed | Same code path; suppressed in replay |
| Failure on a denied tool | n/a | `403`, and the call never reaches the backend |

The restriction is layered rather than relying on one control: the deny list hides engineer-only tools, the proxy strips and overwrites identity arguments, and the backend itself scopes data by tenant. In the toy domain, an external call for another tenant's hive returns "not found", and the tests assert it with the model explicitly passing the other tenant and the internal-notes flag.

**Trade-offs and risks** of exposing an internal server externally:

- **One mistake exposes everything.** A new tool is internal by accident if nobody puts it on a deny list. A safer default is an allow-list for the external profile; the example uses a deny list to show the semantics, and `restricted_to` converts it.
- **Identity must come from outside the model.** If a single hidden name is missed, the model can set it. Hence the test that sweeps every external schema for identity arguments.
- **Backend scoping is the real boundary.** The proxy is defence in depth. If the backend trusts its caller's tenant argument, a bug in the proxy is a data leak.
- **Shared tools couple release cycles.** A change made for engineers changes the customer surface. The audience tests are the guard.
- **Error text can leak.** Internal tools may return detail that is fine for an engineer and not for a customer.

## The eval harness

Two kinds of check, chosen for different failure modes:

- A **deterministic boundary evaluator** looks for a route token in the response. An in-scope or refused question must not contain one, and a question that belongs elsewhere must contain exactly the right one. It is a regular expression, so it is cheap and has no variance.
- A **judge** scores quality against required facts and returns a verdict, mapped to a score: `PASS` 1.0, `LIMITED` 0.7, `UNABLE` 0.3, `FAIL` or error 0.0. In the example the judge is a rule-based stub behind a `Judge` protocol, so a real model can be swapped in. I noticed in the original that a second, drifted copy of the verdict map existed with different values (read, not run), which is the argument for one map in one place.

Results are saved per experiment with an `is_baseline` flag in metadata, one baseline per agent and suite. `check-regression` compares per-question scores to the baseline and fails when any question drops by more than ten per cent *relative to its baseline*. Exit codes are `0` clean, `1` regression, `2` tool error, so a missing baseline is not mistaken for a pass. The tests pin the edge: 1.0 to 0.9 passes, 0.7 to 0.6 fails.

A/B runs push the same cases through several variants with the same judge. The example includes an ablation of a "hints" component that changes the response text but no required fact. The result is a delta of zero, and the tool says so ("shows no measurable effect; do not claim it helps"). I included a negative result on purpose: an eval harness that can only report wins is not measuring anything. The ablation is a stub on a toy suite and says nothing about any real component.

## Observability

A thumbs up or down from the user becomes a score on the trace (up 1.0, down 0.0; anything else is dropped).

<div class="callout callout-story"><strong>The metric that measured its own telemetry</strong><p>In the original (read, not run), a failure-rate view counted root traces with no user, no session, empty output and zero cost as failed queries. Those were not queries: they were telemetry calls that had opened their own root trace. The fix had two parts: record telemetry as a child span of the query trace, and filter metrics to traces whose name matches the query-trace prefix. I am not quoting the original's numbers. The reimplementation reproduces the shape in <code>tests/test_tracing.py</code>: 4 traces and 3 failures before the filter, 2 and 1 after.</p></div>

## Conversation replay

Real conversations are the most realistic tests and contain personal data. The pipeline:

1. **Scrub** with a keyed hash (HMAC-SHA256). The same input and salt always give the same pseudonym, so the same person stays the same person across turns, and a different salt gives different ones. Emails map to a reserved example domain, phone numbers to a reserved prefix. Short digit runs such as dates and counts are left alone. Scrubbing already-scrubbed values is a no-op.
2. **Upsert idempotently** into a dev database with `ON CONFLICT DO UPDATE`, and delete turns the new version no longer has, so running it twice is the same as running it once. A stage guard refuses anything that is not a known dev stage or whose URL looks like production.
3. **Replay with side effects suppressed.** A decorator turns a side-effecting function into a no-op when `REPLAY_MODE` is exactly `"1"`. It is read at call time, never at import, works on sync and async functions, and `"true"` does not count. The test checks all of these.
4. **Diff per turn** against what production did: did the same tools run in the same order, and how similar is the response text (a `difflib` ratio).

## Testing approach

There are 48 tests, run serially. Each bug has a named regression test, and each security property is asserted from the attacker's side: the model passes the other tenant and the internal flag, and the test expects neither to take effect. Everything is deterministic, with no network and no clock.

## Limits and honest caveats

- **The stub judge is not a judge.** It checks that facts appear. A real model judge has variance and bias that this does not show.
- **The toy suite is tiny.** Seven cases cannot detect real regressions in a real domain.
- **Replay similarity is a text ratio.** It flags change, not correctness.
- **Pseudonymising is not anonymising.** Free text can carry identifying detail that regexes do not catch. A real pipeline needs review of the scrubber's misses.
- **The SDK semantics of allowed and disallowed** are from documentation I read, not from a run here.
- **Everything about the original** is read, not run.

## What I'd do next

- Make the external profile an allow-list by default and fail closed for new tools.
- Run the judge several times and report variance next to the score.
- Add a scrub-miss report that samples scrubbed text for human review.
- Track the thumbs-down rate per question type, joined to the eval suite, to find questions worth adding.
