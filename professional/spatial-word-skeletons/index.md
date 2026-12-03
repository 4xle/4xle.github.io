---
layout: project
title: "Compact spatial skeletons for LLM agents"
track: "Geospatial & data"
summary: "Short text skeletons of geometry, so an agent can answer where-is-what questions without reading raw coordinates. A from-scratch re-derivation."
tags: [python, geospatial, llm-agents, context-engineering, hooks, testing]
role: "Designed and built"
order: 13
media: spatial-word-skeletons
---

{% include video.html name="overview" %}

## The problem

A model asked about a GeoJSON file reads the coordinates as text. A polygon with a few hundred vertices is thousands of tokens of digits, and the model cannot do geometry with them. It can only skim them. Most of the questions an agent actually asks are relational: which of these shapes is nearest, which lies to the east of that one, can these two touch at all. Those need a coarse picture of where each shape sits, not every vertex.

So the tool I shipped privately gave the agent a compact skeleton of each geometry instead, and let it ask for more detail only when a question needed it.

## What I built

A Python tool, used inside an agent harness, that turned geometry into short fixed-width text. As I read it (read, not run):

1. **Fixed-width location words.** A point becomes a short word built by interleaving the digits of its offsets in a nested grid, so that sorting words sorts points along a space-filling curve.
2. **Skeleton rows for shapes.** A polygon became a cover cell plus the occupied cells beneath it, a line became a path of cells, and each row carried a short integrity tag so a stale skeleton could be detected.
3. **Progressive disclosure.** The skeleton first, then vertex ranges on request, then a coarse relation between two shapes.
4. **Harness interception.** A pre-tool-use hook redirected reads of large geo files to a cached skeleton, and a proxy on query output replaced oversized geometry values.
5. **A benchmark.** A comparison of skeleton against raw geometry on relational questions, checked with a geometry library. I read its README and did not run it, so I do not quote its figures.

## The reimplementation in this repo

The shipped code is private. The example here is a **re-derivation**: written from scratch for this portfolio, from the idea and not the code, and run only on synthetic geometry. It differs from the original in places, and the deep dive says where.

- A word is six chunks, each one decimal digit of x and one of y, so each chunk picks a cell in a 10x10 grid nested inside the previous one. `14.72.01.87.30.38` is one point.
- Prefix means containment candidate. A longer shared prefix suggests closeness. The first chunk where two words differ gives a direction by table lookup.
- A skeleton row looks like `F1 poly n=5 W=~ C=33,34,43,44 #e63f`: shape, vertex count, cover, occupied cells, integrity tag.
- `relate()` works from two rows only. It can certify **disjoint**, give a direction, and report cover nesting as a candidate.
- The hook is a Protocol-injected function that rewrites a single `cat`, `head`, `tail` or `jq` of one large geo file, and passes everything else through untouched. The hook shape is the one in [agent secret guard](../agent-secret-guard/), and the reason for saving context is the one in [MCP search gateway](../mcp-search-gateway/).
- The query-output proxy replaces a value only if it parses at runtime as a geometry and is over a size threshold. It never reads the SQL.

## Outcome

These figures are from my own example run, on synthetic shapes. They are not measurements of the original.

- 130 tests pass, run serially. They include a comparison against `shapely` on 400 generated pairs.
- A 14-polygon file averaged 28,647 bytes raw and 1,317 bytes as a skeleton, about 21.8 times smaller.
- Of 200 truly disjoint pairs, `relate()` certified 99 as disjoint, with no wrong claims. The other 101 were reported as "not disjoint", which is a candidate and not a fact.
- The direction table agreed with the sign of the centroid offset on 455 of 522 axis checks. It is a coarse guide.
- `relate()` took about 0.02 ms per pair.

The lesson is that a skeleton is a lossy index and has to say so. Only `disjoint` is certain. Everything else is a candidate to verify against the raw geometry, and precise questions such as area or exact distance are out of reach.

## Skills demonstrated

- Designing a compact, sortable encoding and reasoning about what it can and cannot prove
- Exact integer geometry, with soundness tested against an independent library
- Agent-harness hooks that fail open and never raise
- Context engineering: progressive disclosure and replacing bulk data with a summary
- Honest reporting of limits and of which claims were run and which only read

## Links

- [Deep dive: encoding, soundness and limits](deep-dive/)
- [Example code on GitHub](https://github.com/4xle/4xle.github.io/tree/main/professional/spatial-word-skeletons/example)
