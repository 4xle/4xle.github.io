---
layout: project
title: "A domain-expert agent platform and its harness"
track: "AI systems"
summary: "A specialist chat agent built on tool servers, plus the harness around it: hidden-parameter proxy, eval regression gate, feedback traces, scrubbed replay."
tags: [python, llm-agents, mcp, evaluation, observability, testing]
role: "Designed and built"
order: 11
media: domain-agent-platform
---

{% include video.html name="overview" caption="A question is answered by a tool-using agent; every turn is captured, scored against a baseline and replayable without side effects." alt="Animated overview of a chat agent calling tools through a hidden-parameter proxy, with session capture, an evaluation gate and a scrubbed replay path" %}

## The problem

A chat agent for a specialist domain is mostly not a prompt. It is a set of tools over real data, a rule for what the agent may and may not answer, and a way to tell whether a change made it better or worse. Without the last part, every prompt edit is a guess, and every incident is found by a customer.

The same tools also have to serve two audiences. Engineers want broad, unscoped access. A customer-facing agent must never be able to name another customer's identity or reach an engineer-only tool, however the model is prompted.

## What I built

The original is a private system, so this page describes its shape and the example in this repo reimplements the ideas on a toy beekeeping domain. In the original, as I read it (read, not run):

1. **An agent runner** built directly on the vendor SDK, one small module per concern, with every session captured as JSONL.
2. **A hidden-parameter proxy** between the model and the tool backend. Identity and safety arguments are removed from the schema the model sees and filled in server-side from the authenticated request.
3. **An eval harness**: a deterministic evaluator for scope boundaries, an LLM judge with a verdict-to-score map, stored baselines, and a regression gate that fails a build when a question's score drops by more than ten per cent.
4. **Feedback and tracing**: thumbs up or down recorded as scores on the trace, and a fix for orphan traces that were polluting failure metrics.
5. **A conversation replay harness**: scrub personal data with deterministic pseudonyms, load the conversation idempotently into a dev database, re-run it with side effects suppressed, and diff each turn against production.
6. **One tool server, two audiences.** The internally built tool server was reused for the customer-facing agent through a restricted profile, rather than writing a second set of tools.

## The example in this repo

A dependency-free Python library with a scripted model and a rule-based stub judge, so everything is deterministic:

- `HiddenParamProxy` with one regression test for each of the three bugs from the original's history.
- `ToolPolicy` with the real `allowed` versus `disallowed` semantics.
- `AudienceSurface`: one backend, an internal and an external profile, and tests that the external profile cannot call engineer-only tools or override injected parameters.
- A boundary evaluator, a judge with a verdict map, baselines, a regression gate whose exit codes are tested, and an A/B run that reports an honest negative ablation.
- Feedback scores, orphan-trace filtering, pseudonyms, an idempotent upsert, a `REPLAY_MODE` decorator and a per-turn replay diff.

## Outcome

The example passes 48 tests. Its scores come from stubs and are labelled "example run, stub judge, not a benchmark". I have no production scores to quote and I do not make any claim about accuracy of the original.

The lesson that recurs is that the failure modes are in the plumbing, not the model. Each of the three bugs, the polluted metric and the tool-permission confusion was a harness problem that a test could pin once it was understood.

## Skills demonstrated

- Designing a tool surface that is safe to expose to an untrusted caller
- Evaluation design, including a regression gate and an honest negative result
- Observability for agents, and spotting when a metric is measuring itself
- Privacy-preserving replay of real conversations
- Tests that pin each bug that was found

## Related work

Rather than repeat them here: [llm-provider-failover]({{ '/professional/llm-provider-failover/' | relative_url }}) covers streaming failover between model providers, [mcp-search-gateway]({{ '/professional/mcp-search-gateway/' | relative_url }}) covers the gateway that lets agents search for tools, [agent-secret-guard]({{ '/professional/agent-secret-guard/' | relative_url }}) covers keeping secrets away from agents, and [graph-agent-eligibility]({{ '/professional/graph-agent-eligibility/' | relative_url }}) covers an agent that walks a rules graph.

## Links

- [Deep dive]({{ '/professional/domain-agent-platform/deep-dive/' | relative_url }}): the three-bug story, allowed versus disallowed, eval design, replay, and reusing an internal server externally
- [Example code on GitHub](https://github.com/4xle/4xle.github.io/tree/main/professional/domain-agent-platform/example)
