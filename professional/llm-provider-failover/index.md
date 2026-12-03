---
layout: project
title: Streaming LLM failover that never splices answers
track: "AI systems"
summary: "A gateway that falls back to a second LLM provider only while nothing has reached the user, with a circuit breaker and credential isolation for the backup path."
tags: [python, asyncio, reliability, llm, streaming, security]
role: "Designed and built"
order: 1
media: llm-provider-failover
---

{% include video.html name="overview" caption="Fail over before the first word; after it, stop honestly." alt="Animated overview of a gateway switching to a backup provider only before any words are shown" %}

## The problem

A conversational assistant streamed its answers from a single hosted model provider. If that provider had an outage or a bad spell, every user would feel it: requests would hang or fail outright. A second provider serving an equivalent model was available, so the obvious fix was "on error, try the other one".

Streaming makes that fix dangerous. Once the first few words are on the user's screen, retrying elsewhere does not recover the answer; it appends a *different* answer from a different model to the half you already showed. The user sees a sentence that starts one way and finishes another. A silent provider is also its own failure mode: no error ever arrives, the request just waits.

## What I built

A failover path in the streaming gateway, built around one rule: **a request may move to another provider only while no output has been committed downstream.**

- Before the first chunk reaches the client, any failure (an error or silence past a first-chunk timeout) is invisible, so the gateway quietly retries on the backup provider.
- After the first chunk, a failure ends the request honestly as *interrupted*. The partial answer stands and the backup is never called.
- In the shipped version, the backup provider's SDK ran in a subprocess whose environment had the primary's key blanked out and which used its own least-privilege credential. In this reimplementation, each provider's subprocess gets an allowlisted environment containing only its own credentials.

## How it works

A counter of committed chunks sits between the provider stream and the client. It is incremented *before* each write, so a write that fails half-way is still treated as committed. The failover loop checks that counter and nothing else. A failure writing to the client is classed separately from a provider failure, so a disconnected user never triggers a call to another provider.

The first-chunk timeout is armed only until the first event arrives and then disarmed for the rest of the request, so long answers are never cut off. The public example adds a three-state circuit breaker per provider, so a provider that keeps failing is skipped without costing each request a timeout.

## Outcome

The fallback ran in production as the guard against provider outages. A few months later, primary traffic moved behind a dedicated LLM proxy that took over routing between providers, and the direct fallback was removed as redundant. That is the right ending: the provider choice moved into the proxy, but the rule about committed output still applies in the application, which is the only place that knows what the user has already been shown.

Two bugs found during review shaped the design, and both are in the [deep dive]({{ '/professional/llm-provider-failover/deep-dive/' | relative_url }}): a counter incremented after the write, and a test for hangs that never actually hung.

In the example in this repo, a silent provider with a 200 ms first-chunk timeout fails over in about 201 ms (measured on the example in this repo).

## Skills

- Async Python stream control: `asyncio.timeout` rescheduling, `aclosing` for early-exit generators
- Failure classification: provider faults versus downstream faults versus timeouts
- Circuit-breaker design with an injectable clock for deterministic tests
- Least-privilege credential handling for subprocesses

## Links

- [Deep dive]({{ '/professional/llm-provider-failover/deep-dive/' | relative_url }}): design decisions, the two bugs, limits and threat model
- Example code: a dependency-free Python package with 30 offline tests, in `professional/llm-provider-failover/example`
