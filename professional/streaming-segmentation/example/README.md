# streamseg

Out-of-core Felzenszwalb graph segmentation for single-band rasters that are
too large to segment in memory.

The raster is processed in horizontal strips. Each strip's edges are sorted
and spilled to a Parquet run, the runs are merged back in one global order,
and a union-find (compiled with Numba) consumes that stream. In this example the
result is **identical** to the example's own whole-raster run, not an
approximation with stitched seams. A Numba majority filter cleans up label noise afterwards.

This is a from-scratch re-implementation of a pattern, written against
synthetic rasters. The identity above is a property of this example. The
production port that inspired it was not bit-identical to the original
implementation: its output differed slightly, negligibly for the downstream
use but present, and that difference was not measured here. It needs no network access and no data files.

## Run it

```bash
uv run pytest                                   # 74 offline tests
uv run python bench/benchmark.py --size 2048    # in-memory vs streaming
uv run python bench/benchmark.py --size 4096 --strip-rows 512
```

The benchmark runs each mode in its own subprocess, reports wall time and
peak RSS above a warmed-up baseline, and checks that both modes of this example produce
byte-identical labels (by sha256).

## What is in here

| Module | Responsibility |
|---|---|
| `synthetic.py` | `make_raster`: piecewise-constant regions plus noise, seeded |
| `edges.py` | 8-connected edges for a band of rows; `edge_id = pixel * 4 + direction`; the haloed Gaussian blur; the packed `(weight, edge_id)` sort |
| `spill.py` | `write_run` (one sorted Parquet run per strip) and `merge_runs` (batched k-way merge with a watermark) |
| `unionfind.py` | Flat-array union-find with path halving and union by size; the merge pass and the small-segment pass |
| `segment.py` | `segment_in_memory` (the baseline) and `segment_streaming` |
| `modefilter.py` | Parallel majority filter for label rasters |
| `reference.py` | A slow, obvious pure-Python oracle the tests compare against |

## Why the example is exact

Five rules, each with a test (these hold for this example, not as a claim about the production port):

1. **Every edge has one owner.** A strip owns the edges whose *source* pixel
   (upper or left end) lies in it, and reads one extra row of look-ahead for
   the edges that point down out of it.
2. **The blur sees real neighbours.** Each strip is blurred with a halo of
   `int(4 * sigma + 0.5)` rows either side, then cropped. The rows match the
   whole-image blur bit for bit.
3. **Ties have a total order.** Edges sort by `(weight, edge_id)`, and the id
   does not depend on how the raster was cut, so the merge order is the same
   for any strip height.
4. **The merge never emits out of order.** `merge_runs` emits only keys at or
   below the smallest last key of the loaded batches.
5. **Both passes see the global order.** The small-segment pass re-merges the
   runs rather than reusing a partial order.

## Memory

| Structure | Size |
|---|---|
| Union-find state | 20 bytes per pixel (int64 parent, int64 size, float32 internal) |
| Edges in flight while building | one strip: about 4 edges per pixel x 12 bytes |
| Edges in flight while merging | `runs x batch_rows` x 12 bytes |
| Disk | all edges, zstd-compressed |

## Measured numbers

Measured on the example in this repo, Apple M4 Pro (14 cores), Python 3.13,
synthetic rasters. The machine was not idle, so treat timings as indicative.

| Raster | Mode | Time | Peak RSS above baseline |
|---|---|---|---|
| 2048 x 2048 | in memory | 3.1 s | +608 MiB |
| 2048 x 2048 | streaming | 4.3 s | +248 MiB |
| 4096 x 4096 | in memory | 16.0 s | +2415 MiB |
| 4096 x 4096 | streaming (512-row strips) | 17.3 s | +424 MiB |

Both modes produced the same 384 segments with identical label hashes on the
4096 raster; streaming spilled 344 MiB across 8 runs. On the same raster the
radius-1 majority filter took 0.06 s against 0.52 s for
`scipy.ndimage.median_filter`.

## Limits

- Single band only; NaN or infinite pixels are rejected, so fill nodata first.
- The union-find state is still O(pixels) in memory. Streaming bounds the
  edges, which are the larger structure, not the labels.
- The caller owns `workdir`: it must exist, must not already hold runs, and
  needs room for every edge.
- Numba compiles on first call (cached afterwards), which costs a few seconds
  once per environment.
