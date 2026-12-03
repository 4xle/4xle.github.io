---
layout: deep-dive
title: "Compact spatial skeletons for LLM agents: deep dive"
parent: spatial-word-skeletons
media: spatial-word-skeletons
---

{% include video.html name="internals" %}

## Context and constraints

Throughout, **"the original"** means a private tool I shipped, and **"this reimplementation"** means the example code in this repo, written from scratch for the portfolio and run only against synthetic geometry. I read the original's source and README to write this page. I did not run it, so every claim about its behaviour is labelled read, not run. Every number below is labelled "example run, synthetic" and comes from the reimplementation.

The constraints that shaped the design:

- An agent has a limited context window, and coordinates are expensive text that a model cannot compute with.
- The summary has to be plain text, short, and stable enough to cache.
- A wrong confident answer is worse than "I don't know", so the encoding has to be clear about what is certain.
- A hook that fails can block the agent, so the interception code must never raise.

## Design decisions

### Words from interleaved digits

Coordinates sit on a 0..100 square, quantised to 10^6 integer units per axis. A word has six chunks. Chunk `k` holds one decimal digit of x and one of y, which picks one of 100 cells at depth `k`, and each grid nests inside the cell chosen before it. The text form joins the digit pairs with dots, and `~` is the empty word. The point at x=42.1708, y=17.0833 becomes `14.72.01.87.30.38`.

Because the digits are interleaved, sorting words as text sorts points along a Z-order curve. Nothing else is needed to get a curve order from sorted rows.

Four readings follow from the structure:

- **Prefix-of** says one cell contains the other point: a containment candidate.
- **Shared prefix length** approximates closeness. In the example, `14.72.01...` and `14.72.25...` share two chunks, and `08.91...` shares none with either.
- **First differing chunk** gives a direction. Compare the x digits and y digits, take their signs, and look up the pair in a table with y pointing up. Axes that tie at that chunk are unresolved, and the table does not guess them.
- **Sorted rows** give curve order.

### Shapes as cover plus cells

A polygon row records a **cover**, the longest common prefix of all its vertices, then the occupied cells below it as suffixes. A line is an ordered path of cells. A row looks like this:

```text
F1 poly n=5 W=~ C=33,34,43,44 #e63f
L1 line n=3 W=~ P=81>82>83>84 #915c
P1 point n=1 W=14.72.01.87.30.38 #ef72
```

Depth is adaptive, with a cap of 32 cells per shape, so a thin shape is not drowned in cells and a large one is not reduced to a single block. The last field is a two-byte BLAKE2b tag of the geometry. `expand` takes an optional tag and refuses when it no longer matches, so a stale skeleton fails loudly before any vertices are returned.

<div class="callout callout-story"><strong>The empty cover</strong><p>Two shapes straddling the middle grid line have no shared first chunk, so the cover is the empty word. My first version then listed whole-plane cells and produced a coarse, useless row. Choosing the cell depth adaptively, under the cap, fixed it. The rows `W=~` in the examples are that case, and it is common.</p></div>

### Exact integer geometry, and what that buys

The predicates in `cells.py` use integers only: segment against rectangle, point in ring, rectangle overlap. There is no floating-point tolerance to argue about. That matters for one claim: if no closed cell rectangle of shape A touches a closed cell rectangle of shape B, the shapes cannot touch, because each shape lies inside its own cells. A missed cell would make that unsound, so the cell enumeration is conservative and the test suite checks it.

`relate()` therefore returns three things, with different strengths:

- **disjoint**: certain.
- **direction**: from the table, on the cell boxes.
- **cover nesting**: a candidate only. Cover cells at different depths mean nesting is not proof of containment.

### Progressive disclosure

The agent reads the skeleton first. If a question needs more, `expand FILE ID a..b` returns vertices `a` to `b-1` of one feature, with an optional tag check. If a question is relational, `rel` gives the coarse relation from rows alone. The aim is that the common path costs a few hundred tokens and the expensive path is taken only on purpose.

### Hook and proxy

The hook uses the pre-tool-use JSON shape: a reply with `hookSpecificOutput`, `permissionDecision: allow` and an `updatedInput`. File sizes and the renderer are injected through two `Protocol` classes, so the tests need no real files.

- A `Read` of a geo file over the size limit is redirected to a cached skeleton.
- A Bash command that is a single `cat`, `head`, `tail` or `jq` of one large geo file becomes `spatialskel skeleton FILE`.
- Compound commands, pipes, redirects, substitutions, here-docs, commands naming a second file, small files and anything unparseable pass through untouched.
- It never raises and always exits 0.

The passthrough rules are deliberately more conservative than the original's, which I read and did not run. A rewrite that changes what a pipeline receives is a worse failure than a missed saving. For the shape of this interception, see [agent secret guard](../agent-secret-guard/), and for why saving context matters at all, see [MCP search gateway](../mcp-search-gateway/).

The query-output proxy replaces a field only if two things hold: it parses at runtime as GeoJSON or WKT/EWKT, and it is over 256 bytes. It never inspects the query. An alias such as `AS geom` on a scalar cannot fool it, because it never looks at the SQL. Tab and `|` separators are preserved, and geometry it cannot represent, such as multi-part shapes or values outside the square, is left as it was.

<div class="callout callout-note"><strong>Why parse, rather than match a column name</strong><p>A column name is a claim made by whoever wrote the query. Parsing the value is a fact about the output. The test suite includes a scalar aliased `geom` and prose that merely starts with `POLYGON`, and both pass through byte-identical.</p></div>

## Testing strategy

130 tests, run serially. The ones that carry weight:

- **Against an independent library.** `shapely` is a test-only dependency. Over 400 generated pairs, every `disjoint` verdict is checked against exact intersection. Grid-snapped shapely geometry agrees with the integer predicates exactly.
- **Word properties.** Round-trips, prefix and ordering laws, and the direction table on every sign combination.
- **The hook.** Large and small files, compound commands, pipes, redirects, here-docs, second files and garbage input. The never-raises contract is a test.
- **The proxy.** Scalars, prose, near-miss JSON and table cells must come back byte-identical.
- **The real entry point.** The CLI tests run it as a subprocess and check exit codes: 0 success, 1 failure, 2 usage.

<div class="callout callout-warning"><strong>A test that told me my generator was wrong</strong><p>Early runs flagged some of my synthetic shapes as invalid polygons. The cause was the generator, not the tool: random angles allowed self-touching blobs, and centres near the edge pushed vertices out of the square. I fixed the generator with jittered angles and kept centres clear of the edge. Recall then dropped slightly, and I lowered the test's floor to match the honest figure and did not tune the data until it passed.</p></div>

## Performance

Example run, synthetic, on a laptop:

| Measure | Result |
| --- | --- |
| A 14-polygon file, raw | 28,647 bytes mean |
| The same file as a skeleton | 1,317 bytes mean, about 21.8 times smaller |
| `relate()` | about 0.02 ms per pair |

The original's README quotes its own size and accuracy figures. I read them and did not run them, so I do not repeat them here. The bench script in `example/bench/` regenerates the numbers above.

## Limitations

The skeleton is lossy on purpose, and these limits are not bugs to be fixed away.

- **Only `disjoint` is certain.** In the example run, 99 of 200 truly disjoint pairs were certified, with no wrong claims. The other 101 came back as "not disjoint", which is a candidate and not a fact. Recall is about 49.5 percent.
- **False-positive candidates.** Two close parallel lines share cells and never meet.
- **Proximity is sufficient, not necessary.** Neighbours across a top-level grid line share no prefix at all, so a long shared prefix means close but a short one does not mean far.
- **Direction is coarse.** The axes agreed with the centroid sign on 455 of 522 checks. It is fully consistent against the cell-box centres, which is the thing it actually computes, but a shape can lean the other way inside its cells.
- **Precise questions need raw geometry.** Area, exact distance and true intersection are out of reach by design.
- **Limited geometry.** Single-ring polygons, lines and points inside the square only. Holes, multi-part shapes and out-of-range values are not represented, and pass through untouched.
- **Synthetic only.** I have not run the reimplementation on real data, and the figures say nothing about it.

## What I'd do next

- Support holes and multi-part geometry, with a row format that marks the parts.
- Add a second, finer certain test, such as certifying "contains" from cells fully inside a polygon, so recall on relational questions rises.
- Handle neighbours across a grid line by also emitting the adjacent cover, so shared-prefix proximity has fewer misses.
- Measure with a real agent: does the skeleton change which tool calls it makes and whether its relational answers are right? That is the claim the benchmark framing is for, and I have not tested it here.
