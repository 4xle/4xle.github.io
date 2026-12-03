# spatialskel (example)

A small, from-scratch Python library that turns geometry into compact text "skeletons" an LLM agent can read instead of raw coordinates. It is a generic re-derivation of a technique, written for this portfolio against synthetic geometry only. It is not a copy of any production tool.

Requires Python 3.10 or later. No runtime dependencies. `shapely` is a test-only dependency, used to check the skeleton's answers against exact geometry.

## Run it

```bash
uv run spatialskel skeleton shapes.geojson          # skeleton of every feature
uv run spatialskel expand shapes.geojson F2 0..20   # vertices 0 to 19 of F2 (end exclusive)
uv run spatialskel expand shapes.geojson F2 0..20 --tag 1a2b   # refuse if F2 has changed
uv run spatialskel rel shapes.geojson F1 F2         # coarse relation from skeletons only
uv run spatialskel proxy -- cat result.txt          # replace big geometry values in output
echo "$PAYLOAD" | uv run spatialskel hook          # pre-tool-use hook (JSON on stdin)
uv run pytest                                       # tests (run serially)
uv run python bench/run_bench.py                    # skeleton versus raw, checked with shapely
```

## The encoding in one screen

Coordinates live on a 0..100 square (a stand-in for longitude and latitude), quantised to 10^6 integer units per axis. A **word** is six chunks, each holding one decimal digit of x and one of y. Chunk `k` says which of the 10x10 cells you are in, at depth `k`, so the grid nests. Text form is `yx` digit pairs joined by dots, for example `14.72.01.87.30.38`; `~` is the empty word.

- If word A is a prefix of word B, B lies in A's cell: a containment candidate.
- A longer shared prefix means the points are in a smaller common cell, so usually closer.
- The first chunk where two words differ gives a direction: compare the x digits and y digits and look the signs up in a table. Axes that tie at that chunk are unresolved.
- Sorting words sorts points along a space-filling (Z-order) curve.

A skeleton row records the shape as a **cover** (the longest common prefix of every vertex) plus the occupied **cells** below it, as suffixes:

```text
F1 poly n=5  W=~ C=33,34,43,44 #e63f
L1 line n=3  W=~ P=81>82>83>84 #915c
P1 point n=1 W=14.72.01.87.30.38 #ef72
```

`n` is the vertex count and `#xxxx` is a 2-byte BLAKE2b tag of the geometry, so a stale skeleton is detected before anything is expanded.

## What it can and cannot say

- `disjoint` is **certain**: no occupied cell of one shape touches an occupied cell of the other. Cells are closed rectangles, and the integer geometry is exact, so a missed cell cannot make this unsound.
- "Not disjoint" is only a **candidate** for contact. Two close parallel lines share cells and never meet.
- Cover nesting is a containment **candidate**, not a proof.
- A shared prefix is sufficient for nearness but not necessary: neighbours across a top-level grid line share no prefix.
- Precise questions (area, exact distance, true intersection) need the raw geometry. `expand` fetches vertex ranges when they are wanted.
- Representable geometry: single-ring polygons, lines and points inside the 0..100 square. Holes, multi-part geometry and out-of-domain values are not represented and pass through untouched.

## Modules

| Module | Role |
| --- | --- |
| `word.py` | encode, truncate, prefix, shared prefix, direction table |
| `geometry.py` | `Feature`, `Document`, parsing GeoJSON and WKT, integrity tags |
| `cells.py` | exact integer segment, rectangle and point-in-ring predicates; cell enumeration |
| `skeleton.py` | build, render and parse rows; `expand` with stale-tag check |
| `relate.py` | disjoint, direction and cover nesting from two skeletons |
| `hook.py` | pre-tool-use rewrite of large geo reads and single dump commands |
| `proxy.py` | replace a value only if it parses as geometry and is over a size threshold |
| `synth.py` | invented star-shaped blobs and random-walk lines |
| `cli.py` | the commands above |

## Hook behaviour

- `Read` of a `.geojson` file over the size limit is redirected to a cached skeleton file.
- A Bash command that is a single `cat`, `head`, `tail` or `jq` of one large geo file becomes `spatialskel skeleton FILE`.
- Compound commands, pipes, redirects, substitutions, here-docs and commands that name a second file pass through untouched, as do small files and anything it cannot parse.
- The hook never raises and always exits 0, because a failing hook can block the agent.

## Proxy behaviour

A field is replaced only if it parses at runtime as GeoJSON or WKT/EWKT geometry **and** exceeds 256 bytes. The proxy never reads the query, so an alias such as `AS geom` on a scalar cannot fool it. Tab and `|` separators are preserved. Geometry it cannot represent is left as it was.

## Tests

`uv run pytest` runs 130 tests serially. They include a 400-pair comparison against `shapely`: every `disjoint` verdict is checked against exact intersection.
