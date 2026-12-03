---
layout: project
title: "Treating LLM-written parsers as untrusted input"
track: "Platform & tooling"
summary: "A reference resolver that falls back through fetch, parse and search, and lets an LLM write a parser only after an AST screen and a sandboxed held-out test."
tags: [python, llm, sandboxing, ast, security, testing]
role: "Designed and built"
order: 12
media: self-healing-citation-parser
---

{% include video.html name="overview" %}

## The problem

A pipeline that follows references out of documents meets the same failure over and over. A link is dead, a page moved, or a source lists its references in a layout nobody has written a parser for. Each new layout is a small engineering task, and the long tail of layouts does not end.

One answer is to let a language model write the missing parser. That solves the tail and creates a different problem: the parser is code that a model produced, and nobody has read it. Running it inside the pipeline process is executing untrusted input. The design question is what a host should require before it lets that code run at all, and what it should keep doing afterwards.

## What I built

A resolver for reference lists, with a self-healing step for formats it cannot yet read. In the shipped tool (read, not run):

1. **Tiers that fall through.** Fetch the URL directly. If that fails, ask a model to read the reference block and extract the link. If that fails, search the web. A 404 is re-routed to another location before the next tier is tried.
2. **A parser writer.** When a source's format has no parser, the model is asked to write one, and the result is stored per source and reused.
3. **A gate.** Before a generated parser is accepted it is checked and run against blocks it was not shown.

I am deliberately not naming the sources, the prompts or the pipeline around it. The example in this repo keeps the mechanism and nothing else.

## The reimplementation in this repo

The shipped code is in a private repository, so the example is a from-scratch reimplementation using invented formats and reserved hostnames. It runs offline: the model, the fetcher and the search client are all behind interfaces, and the model is a replay client reading hand-written replies. Those replies are not captured from a real model, and the deep dive says what follows from that.

- **Four tiers** behind a small resolver, with the HTTP status handled by one `match` and re-routing kept as a separate candidate list.
- **An AST screen** that rejects imports outside a short allow-list, calls to `eval`, `exec` and `open`, dunder access (including inside strings, which closes the format-string trick), and code that lacks the expected entry point.
- **A subprocess sandbox**: a fresh interpreter in isolated mode, an empty environment, a temporary working directory, CPU and file-size limits, restricted builtins, a guarded import and a wall-clock timeout.
- **A held-out split.** The model sees one block. The parser must then reach a coverage threshold on that block and on blocks the prompt never contained, and the host computes coverage itself rather than trusting what the candidate reports.
- **Persistence with re-checking.** An accepted parser is stored per source, and is screened and sandboxed again each time it is loaded.

## Outcome

On the synthetic example, one run over twelve references in five invented formats resolved eleven. Counts by tier were: direct fetch 1, parse reference block 8, web search 1, re-route 404 1, unresolved 1. The run made seven parser-writing calls and one extraction call. Of the four formats that needed a parser, three were accepted. The fourth was rejected twice for fitting only the block the model had seen, so no parser was stored for it.

A second pass over the same store made two parser-writing calls, both for the format that was never accepted, and none for the three that were. All figures are from an example run, synthetic. They show the mechanism behaves as described. They are not a success rate for real sources.

The suite has 91 tests, run serially, and passes on Python 3.10 and 3.13. Among them, the AST screen is tested against each forbidden construct, and the sandbox against timeouts and crashes.

The main lesson is the limit of the gate. The sandbox is not a security boundary, and an AST screen is a filter, not a proof. The deep dive records three things the gate does not catch and tests them as known limits.

## Skills demonstrated

- Threat modelling LLM output as untrusted code, with an explicit list of what each control does and does not guarantee
- Static analysis with `ast.NodeVisitor` and subprocess isolation with resource limits
- Designing tests around a held-out split so that evaluation data cannot leak into the prompt
- Interface-first design (`ABC`) so that a model, a fetcher and a search client can each be replaced by a fake
- Writing tests that record known gaps rather than hiding them

## Links

- [Deep dive: the trust boundary, the gate and its limits](deep-dive/)
- [Related: agent-secret-guard, the same trust-boundary thinking applied to an agent's secrets]({{ '/professional/agent-secret-guard/' | relative_url }})
- [Example code on GitHub](https://github.com/4xle/4xle.github.io/tree/main/professional/self-healing-citation-parser/example)
