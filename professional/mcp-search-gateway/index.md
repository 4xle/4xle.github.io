---
layout: project
title: A tool gateway that lets agents search instead of read
track: "Platform & tooling"
summary: "An MCP gateway that swaps hundreds of tool schemas for search, load and run, with hybrid ranking, compact output and a single shared daemon."
tags: [python, mcp, llm-agents, search, developer-tooling, process-management]
role: "Designed and built"
order: 7
media: mcp-search-gateway
---

{% include video.html name="overview" caption="Search for the tool, load one, run it." alt="Animated overview: an assistant searches a wall of 151 tools, loads only the one it needs and runs it, reading a fraction of the text" %}

## The problem

An AI coding assistant becomes far more useful when it can call tools: query a database, read a ticket, look up documentation. Each tool arrives with an instruction sheet (its schema), and the assistant reads every sheet before it does any work. With a handful of tools that is fine. With a dozen tool servers it was not: the sheets ate a large share of the assistant's working memory on every conversation, most of them were never used, and the assistant got worse at choosing between near-identical tools.

A quieter cost: every editor window started its own copy of every tool server.

## What I built

A gateway that sits between the assistant and all the tool servers and shows the assistant only a few tools of its own:

- **search_tools**: describe the job in plain words and get back a short ranked list of names and one-line summaries;
- **load_tools**: fetch the full instruction sheet for just the tools you picked;
- **run_tool**: call one, with mistakes returned as fixable messages rather than crashes.

Behind those sits one shared background process per machine. It starts once, is reused by every session, and shuts down only when asked properly, after finishing whatever is still running.

## How it works

- Every backend tool is indexed at start-up by name, summary and argument names.
- Ranking blends two signals: 0.7 × semantic similarity (catches "sum" for "add") and 0.3 × TF-IDF keyword score (keeps exact names on top). Each is divided by its best score first, so neither dominates by scale.
- Lists come back as a header-once table, `[n]{cols}:` followed by rows, whenever that is smaller than the JSON. A decoder proves the round trip.
- Unknown names get "did you mean" suggestions; missing and unexpected arguments are named.
- A file lock plus an atomically written PID file make the daemon a singleton. Before reuse, the PID is checked as parseable, alive, and still ours, because PIDs get recycled.
- Shutdown needs an exact confirmation phrase. The gateway stops accepting calls, writes its own reply first, drains in-flight work, then removes the PID file only if it still names itself.

## Outcome / why it matters

The token arithmetic is the point. In the public example (151 synthetic tools across 12 backends), loading every schema up front costs about 24,707 tokens. The lazy path costs 579 tokens for the four meta-tool schemas plus about 290 per task (134 search, 146 load, 10 result), so one task is about 869 tokens: **96.5% less**, measured on the example in this repo with a documented heuristic tokeniser. The schema bill is paid once per conversation, the lazy bill per lookup, so lazy stays cheaper until roughly (24,707 − 579) / 290 ≈ 83 distinct lookups in a single conversation.

At work the gateway has been the route from our coding assistants to internal tooling since December 2025 (the first multi-backend proxy commit dates from November 2025). The [deep dive]({{ '/professional/mcp-search-gateway/deep-dive/' | relative_url }}) covers a shutdown bug that taught me to decide who owns each lifecycle signal, and why the drain logic treats the shutdown request as an in-flight call.

## Skills demonstrated

- Designing agent-facing APIs around context-window economics
- Hybrid retrieval: embedding similarity blended with TF-IDF, with score normalisation
- Compact, lossless serialisation with a tested decoder
- Process lifecycle on POSIX: `flock`, atomic `os.replace`, PID reuse detection, drain-then-stop shutdown
- JSON-RPC over stdio, and error boundaries that never leak exceptions to the client

## Links

- [Deep dive]({{ '/professional/mcp-search-gateway/deep-dive/' | relative_url }}): trade-offs, mechanism, tests, limits and threat model
- Example code: a dependency-free Python package with 90 offline tests, in `professional/mcp-search-gateway/example`
