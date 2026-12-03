---
layout: deep-dive
title: "Deep dive: out-of-core graph segmentation"
parent: streaming-segmentation
media: streaming-segmentation
---

{% include video.html name="internals" caption="A 6-row by 8-column raster in three strips: edge ownership, sorted runs, the watermark merge, union-find decisions, what tiling gets wrong, and mode versus median." alt="Animated walkthrough of strip edge ownership, a k-way merge of sorted runs, union-find merge decisions, a tiled run splitting regions at seams, and a mode filter compared with a median filter" %}

This page explains how the streaming segmenter works inside, why the example is exact rather than approximately right, where the production port was not, and where it stops. The code excerpts come from the example, a from-scratch version on synthetic rasters. Its batched k-way merge and packed sort key are its own design; the shipped pipeline sorted differently (see below).

## Context and constraints

Felzenszwalb and Huttenlocher's segmentation treats a raster as a graph. Pixels are nodes, and each pixel has an edge to each of its eight neighbours, weighted by the difference in value. The algorithm sorts every edge by weight, then walks the list once. Two regions merge when the edge between them is no heavier than the internal variation of either region, plus a slack of `k / size`. A second pass absorbs regions smaller than a minimum size.

That single global sort is the problem. An 8-connected graph has about four edges per pixel. At 20 megapixels that is 80 million edges, plus the index arrays a sort needs. In the original pipeline the stock implementation took 60 to 90% of the runtime and held the whole graph in memory, and the largest inputs ran out of memory. Even after the graph was streamed to disk, the global edge sort still dominated: the first streaming version measured about 4.1 to 4.8 GB of peak memory at 17.5 to 22 megapixels, and a later weight-bucketed sort brought a 17.6 megapixel raster down to roughly 1.1 to 1.3 GB. Sorting out of core is therefore the part that matters, and it is what the example's merge addresses.

The constraints for a replacement were:

- **Same answer, as near as possible.** Downstream stages and their tuning assumed Felzenszwalb's output, so the aim was to reproduce it. In production the result came very close but was not bit-identical (see "Where the output differs from the original" below); the example is built to be exactly identical to its own reference.
- **Bounded memory** that does not grow with raster area, at least for the part that scales worst.
- **No new infrastructure.** It runs inside an existing Python worker, so a local disk and Python libraries, not a cluster.

## Where the original stopped and the example differs

The production version had both modes: a fused in-memory Numba implementation, which was 3.58 times faster than stock on a 1024 by 1024 raster (3.909 s down to 1.093 s, with peak memory down from 312 MB to 232 MB), and the streaming path, chosen automatically above one megapixel, with roughly four to five times lower peak memory. Its output differed slightly from the original; see the next section. It also replaced a median filter on labels with a Numba mode filter, which was 3 to 5 times faster.

The example rebuilds the same ideas from scratch. Two differences matter.

- **The sort.** Production spilled `(src, dst, weight)` rows per strip to Parquet and ordered them with a global out-of-core sort: first a Polars `scan_parquet(...).sort("weight")`, later an on-disk weight-range bucket sort that bounds memory by the largest bucket. Ties kept input order because the sort was stable. The example instead sorts each strip's run in memory and combines the runs with a batched watermark k-way merge over a packed `uint64` `(weight, edge_id)` key, storing no `src` or `dst` at all. That merge and the explicit tie rule in Decision 2 are my design for the example, not what shipped.
- **The union-find.** The example's uses 20 bytes per pixel (int64 parent, int64 size, float32 internal) with union by size. Production used union by rank with a separate rank array. I kept the wide types so the example reads simply and stays correct past two billion pixels.

## Where the output differs from the original

<div class="callout callout-note"><strong>Not bit-identical in production</strong><p>The optimised production version did not reproduce the original (stock, in-memory) output exactly. The differences were slight and negligible for the downstream use, and they were accepted knowingly.</p></div>

Two cases differ:

- **The production port** changed the implementation (a fused Numba kernel, a streamed edge list, a different sort, a majority filter in place of a median filter). Its labels differed a little from the stock implementation's.
- **The example** is built to be bit-identical to its own in-memory path and to a plain-Python reference, and tests assert that with exact array equality.

Typical sources of this kind of drift in a port like this include floating-point summation order, tie-breaking order for equal-weight edges, blur boundary handling at strip seams, and mode-filter edge handling. Because Felzenszwalb's decisions depend on a global order, a tiny change to a few weights or to tie order can flip a few merges, so small differences are plausible even when each change looks harmless.

## Decision 1: one global order, not stitched tiles

The obvious design is to segment tiles independently and stitch the seams. I rejected it because no stitching rule can recover the right answer. Felzenszwalb's decision for any edge depends on every lighter edge in the whole image, through the sizes and internal differences of the regions they built. A tile that cannot see its neighbour's edges makes different decisions, and a stitching pass only sees the result.

Other alternatives I considered:

- **Overlapping tiles with a margin.** This shrinks the error but cannot bound it. A long, smooth region can grow across any margin.
- **A region adjacency graph merge after tiling.** This is a different algorithm with different output, so it fails the "same answer" constraint.
- **A dataframe engine for the sort.** Production did exactly this, with Polars, and it works; its cost was peak memory, because the global sort was the dominant term. For a dependency-light example I chose a k-way merge over sorted runs instead, which needs only NumPy and PyArrow and keeps the working set at `runs x batch_rows`. That trades in favour of a small, self-contained example; a dataframe sort is not wrong.

So the example's design is an external merge sort feeding the unchanged algorithm. Only the edge list leaves memory, and the union-find state stays put. It is O(pixels), not O(edges), and it is the only structure the algorithm truly needs in random-access memory.

## Decision 2: a sort key that does not know about strips

For the example's streaming run to equal its in-memory run exactly, both must visit edges in the same order, and that includes ties. (Production got this from a stable sort over input order; the explicit key below is the example's own way of making it independent of strip height.) Real rasters have many equal weights, especially after quantisation. Each edge gets an id from its source pixel and direction:

```python
# (dy, dx) for direction codes 0..3: right, down, down-right, down-left.
DIRECTIONS = ((0, 1), (1, 0), (1, 1), (1, -1))
...
ids.append(((ys * width + xs) * 4 + direction).ravel())
```

The id is unique and depends only on the pixel's position in the full raster, so `(weight, edge_id)` is a total order that is the same however the raster is cut. The destination pixel is never stored. It is decoded from the id when needed:

```python
@njit(cache=True)
def _endpoints(edge_id: int, width: int) -> tuple[int, int]:
    src = edge_id >> 2
    direction = edge_id & 3
    match direction:
        case 0:
            return src, src + 1
        case 1:
            return src, src + width
        case 2:
            return src, src + width + 1
        case _:
            return src, src + width - 1
```

Sorting two keys with `np.lexsort` is slow, so the key is packed into one `uint64`. Weights are absolute differences and so are non-negative, and non-negative IEEE floats sort in the same order as their bit patterns. The float32 bits go in the high word and the edge id in the low word. Above about a billion pixels the id no longer fits in 32 bits, and the code falls back to `lexsort`:

```python
bits = self.weight.view(np.uint32).astype(np.uint64)
key = (bits << np.uint64(32)) | self.edge_id.astype(np.uint64)
order = np.argsort(key, kind="stable" if presorted_runs else "quicksort")
```

## Decision 3: ownership and halos at the seams

A strip `[row_start, row_stop)` owns every edge whose *source* pixel lies in its rows. Edges point right or down, so the only edges that leave a strip point into the next one. Building them needs one row of look-ahead. Every edge is built exactly once, by exactly one strip.

The Gaussian pre-blur needs more context than that. A strip blurred on its own reflects at its own edge instead of reading its neighbour's pixels, so its first and last few rows are wrong. The fix is a halo of `int(4 * sigma + 0.5)` rows either side, which is exactly the radius `scipy.ndimage.gaussian_filter` reads at `truncate=4`. The halo is cropped off after the blur:

```python
halo = gaussian_radius(sigma)
lo = max(0, row_start - halo)
hi = min(image.shape[0], row_stop + halo)
window = gaussian_filter(
    image[lo:hi].astype(np.float64), sigma=sigma, mode="reflect", truncate=GAUSSIAN_TRUNCATE
)
return window[row_start - lo : row_stop - lo].astype(np.float32)
```

Every output row then sees the same inputs as in a whole-image blur, so in the example the rows match bit for bit. A test asserts this with `np.array_equal`, not a tolerance.

<div class="callout callout-story"><strong>Two seams that look fine and are not</strong><p>Both seam failures are quiet. On the 6-row by 8-column raster in the animation, replaying only the edges that stay inside a strip, which is what independent tiles do, turns two segments into six. Every seam becomes a boundary, and nothing errors. The blur failure is subtler: without a halo, the middle rows of each strip match the whole-image blur to within 0.05, so a spot check passes, while the rows next to the seam differ. Those differences change a few edge weights, which can flip a few merge decisions, which changes labels far from the seam. The example has a test that pins this failure down (<code>test_blurring_a_strip_without_halo_corrupts_rows_near_the_seam</code>). The real protection is the end-to-end check: streaming must equal in-memory label for label, for strip heights from one row to taller than the raster, with the blur turned on.</p></div>

## The mechanism

### Spilling runs

Each strip's edges are sorted in memory, which is bounded by strip size, and written as one zstd-compressed Parquet file with two columns. Parquet was chosen for columnar compression and batched reads through `iter_batches`, not for anything clever. A raw `.npy` file per column would also work.

### The watermark merge

A textbook k-way merge pops one item at a time from a heap. Running that in Python over tens of millions of edges is too slow, so the merge works in vectorised batches. It holds one batch per run. The smallest *last* key across those batches is the watermark. No unread row in any run can sort below it, because each run is sorted and each loaded batch ends at or above the watermark. Everything at or below the watermark is safe to emit:

```python
while cursors:
    watermark = min(cursor.last_key() for cursor in cursors)
    parts = [cursor.take_through(*watermark) for cursor in cursors]
    yield EdgeBatch(
        np.concatenate([part.weight for part in parts]),
        np.concatenate([part.edge_id for part in parts]),
    ).sorted(presorted_runs=True)
    cursors = [cursor for cursor in cursors if not cursor.exhausted]
```

`take_through` finds the cut with two `searchsorted` calls: one on weight, then one on edge id within the equal-weight range. It refills the run whose batch it emptied. The run that set the watermark is always emptied, so the loop always makes progress. The output is several sorted pieces joined together, which is the case Timsort handles well, hence `presorted_runs=True`. Working memory is `runs x batch_rows` edges, whatever the raster size.

### The union-find

The state is three flat arrays indexed by pixel. `find` uses path halving, and `link` uses union by size:

```python
@njit(cache=True)
def _find(parent: np.ndarray, x: int) -> int:
    while parent[x] != x:
        parent[x] = parent[parent[x]]
        x = parent[x]
    return x
```

The merge pass is Felzenszwalb's predicate as written. Edges arrive in ascending order, so the weight of a merging edge is the new maximum spanning-tree edge of the combined region, and that is its internal difference:

```python
if w <= internal[a] + scale / size[a] and w <= internal[b] + scale / size[b]:
    root = _link(parent, size, a, b)
    internal[root] = w
```

The function processes whatever batch it receives and keeps all its state in the arrays. That is why one batch of everything and a thousand small batches give the same partition. The small-segment pass needs the same global order, so it merges the runs a second time rather than keeping them in memory. Reading the disk again costs less than holding every edge.

### Cleaning labels: mode, not median

Segment ids are names, not quantities. A median filter sorts the ids in a window and takes the middle one. At a junction of three segments it can pick a label that holds one pixel of the window just because its id falls between the others. For the window `[1,1,1,1,5,9,9,9,9]` the median is 5 and the mode is 1. The example's filter is a parallel Numba kernel over rows. It skips windows that hold a single label, which most windows do, and otherwise counts runs in the sorted window:

```python
for i in range(1, window.shape[0] + 1):
    if i == window.shape[0] or window[i] != window[run_start]:
        count = i - run_start
        value = window[run_start]
        if count > best_count:
            best, best_count = value, count
        if value == centre:
            centre_count = count
        run_start = i
return centre if centre_count == best_count else best
```

Ties keep the centre pixel's label, so straight boundaries do not creep. On the 4096 by 4096 benchmark raster it took 0.06 s against 0.52 s for `scipy.ndimage.median_filter`. Part of that gap comes from the uniform-window shortcut and from parallel cores, so it will be smaller on noisy labels or fewer cores.

## Testing

The example's test suite is built around equivalence, not examples:

- **A pure-Python oracle.** `reference.py` is a slow, obvious Felzenszwalb implementation. The Numba in-memory path must match it label for label across seeds and blur settings.
- **Streaming equals in-memory** for eight strip heights from 1 row to taller than the raster, including ones that leave a short last strip, with the blur on. Strip height 1 is the harshest case: every edge that goes down crosses a seam.
- **Edge lists are identical** whether built whole or strip by strip, including edge ids.
- **The merge yields one global order** for every batch size, including batches of one row, and copes with empty runs and no runs.
- **Targeted seam cases**: a region straddling a seam stays one segment, and a real boundary lying exactly on a seam is kept.
- **Mode filter** against a brute-force oracle, plus the junction case where median and mode disagree.
- **Guards**: NaN input (including a NaN confined to the last strip of a streamed raster), non-2-D input, bad parameters, a missing work directory, and a work directory that already holds runs.

The benchmark is separate from the tests. It runs each mode in its own subprocess, so one mode's memory does not inflate the other's. It measures peak RSS above a baseline taken after imports and JIT warm-up, and it compares sha256 hashes of the two label rasters. On 4096 by 4096 the hashes matched, with 384 segments each. In-memory took 16.0 s with +2,415 MiB, and streaming took 17.3 s with +424 MiB, spilling 344 MiB across 8 runs (on a shared machine, so the timings are indicative).

## Limitations

- **Labels stay in memory.** The union-find is O(pixels), 20 bytes per pixel in the example, so total memory is not bounded by strip size. Streaming bounds the edges, which are about four times more numerous than pixels, but at billions of pixels the union-find becomes the ceiling. Only the image pixels and the edges are read strip by strip.
- **Two passes over disk.** The small-segment pass re-reads every run. That is a time cost, traded for memory.
- **Single band, 8-connected, Gaussian pre-blur only.** Multi-band weights would change the edge builder but not the rest.
- **Not faster than in-memory** when in-memory fits. Streaming exists for memory, not speed.

## Threat model and caveats

This is a library that runs on trusted rasters inside a worker, so the realistic risks are operational:

- **Disk exhaustion.** Every edge goes to disk, compressed. A raster that is too large fails while writing, not while merging. The caller should size the work directory, and `StreamingStats.spilled_bytes` reports what was used.
- **Work-directory ownership.** The function refuses a directory that already holds runs. Two jobs sharing a directory would otherwise merge each other's edges and produce a plausible, wrong segmentation. Clean-up belongs to the caller, who created the directory.
- **NaN and infinite pixels** are rejected outright. A NaN weight would break the packed sort key and the merge predicate silently.
- **Integer limits.** Edge ids are int64. The packed key covers ids below 2<sup>32</sup> (about a billion pixels), and a fallback to `lexsort` handles larger ones; a test checks both paths against `lexsort`.
- **JIT cold start.** Numba compiles on first use. In the original deployment that cost about 2 to 5 seconds per fresh worker. `cache=True` amortises it within an environment, not across new containers.

## What I would do next

- **Shrink the union-find.** Narrower types, or keeping `size` and `internal` only at roots in a hash map, would reach the tighter per-pixel footprint the original had.
- **Overlap I/O with compute.** Writing runs and reading merge batches are both I/O-bound, and they could run on a background thread while the union-find consumes the previous batch.
- **Fewer, larger runs.** With hundreds of strips, the watermark advances slowly. A two-level merge, or a bigger first-level sort when memory allows, keeps the number of runs small.
- **Memory-mapped input.** `segment_streaming` validates and blurs one strip window at a time (strip rows plus the blur halo), so passing a `np.memmap` or a windowed raster reader keeps the input off-heap. The finiteness check used to scan the whole array up front, which defeated this; it now runs per strip, and a test pins it. The cost is that a NaN in a late strip is reported only when that strip is reached, after earlier runs have been spilled.
