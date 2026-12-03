---
layout: deep-dive
title: "Deep dive: a monthly composite ETL for disturbance alerts"
parent: opera-disturbance-etl
media: opera-disturbance-etl
---

{% include video.html name="internals" caption="Alignment with mode resampling, the 6 > 3 > max composite, the empty-cell sentinel, success markers, and the per-cell fan-out." alt="Animated walkthrough of a granule being mode-resampled onto a cell, a stack of passes collapsing pixel by pixel under the priority rule, an empty cell receiving a no-data placeholder, a rerun skipping cells with markers, and a failing cell isolated from the rest" %}

This page covers how the monthly composite works, the decisions behind it, and where the public example differs from what ran in production.

The excerpts come from the example in this repo: a from-scratch, numpy-only reimplementation (about 750 lines for the ETL) with 89 offline tests on seeded synthetic granules. It is not the production code. Production used rasterio, GDAL, a cloud object store and a Dask cluster; the example replaces each with something small enough to read in one sitting.

## Context and constraints

- **The input is a public product with its own semantics.** OPERA DIST-ALERT's VEG-DIST-STATUS layer is a 30 m `uint8` raster derived from Landsat 8/9 and Sentinel-2 imagery. Its codes are: 0 no disturbance; 1, 2 and 3 for first, provisional and confirmed detection of a loss under 50 % of vegetation cover; 4, 5 and 6 for the same stages at 50 % or more; 7 and 8 for confirmed-and-finished (under and over 50 %); 255 for no data.
- **The codes are categories, not quantities.** 6 is not "twice" 3. Anything that averages them produces statuses that never occurred.
- **Granules do not line up with the output grid.** Each arrives in its own projection and footprint. The output grid was a fixed national lattice of cells, each 2,560 × 2,560 pixels at 30 m in EPSG:5070.
- **Memory is finite.** A month can hold many passes over one cell. Production workers had 16 GiB each, and code comments record that the naive composite could still run out of memory.
- **Readers need a predictable address.** Every cell and month should have an object at a computable key, even when nothing was observed.

<div class="callout callout-note"><strong>What I inherited</strong><p>An existing weekly pipeline already searched for recent granules, fanned out over grid cells on a cluster, wrote a placeholder for cells with no data, and masked results to forest with an in-memory multiply. I rewrote it and extended it to monthly composites. The composite rule, mode-resampled alignment into an on-disk stack, windowed compositing, the blockwise forest multiply, the background-upload manager with success markers, and the cluster sizing are mine.</p></div>

## Decision 1: a priority rule, not a maximum

The simplest monthly summary is "the highest code seen". That is wrong for this product: 7 and 8 mean *finished*, so a clear-cut confirmed on the 20th and finished on the 28th would report "finished" rather than "confirmed major loss this month". The rule puts the two confirmed codes first:

```python
valid = stack != nodata
out = np.where(valid, stack, 0).max(axis=0).astype(np.uint8)
out[~valid.any(axis=0)] = nodata
out[(stack == CONFIRMED_MINOR).any(axis=0)] = CONFIRMED_MINOR   # 3
out[(stack == CONFIRMED_MAJOR).any(axis=0)] = CONFIRMED_MAJOR   # 6
```

So 6 beats everything, 3 beats everything except 6 (including a higher 5 or 8), and otherwise the highest valid code stands. A pixel that was cloud on every pass stays 255 rather than becoming 0: "not observed" is not "no disturbance". The order of the last two lines is the precedence; writing 6 last means it wins where both appear.

In the example's synthetic month, the clear-cut walks 4 → 5 → 6 → 8 and composites to 6; a thinning that reaches 3 composites to 3; a one-off first detection that never recurs survives as 1 through the fallback.

## Decision 2: align with the mode, never the mean

Granules finer or coarser than the output grid have to be resampled. For a categorical layer the resampler must pick a code that actually occurred. Production used rasterio's `Resampling.mode` when matching each granule onto the cell's grid. The example implements the same idea in numpy, ignoring no-data unless a block is entirely no-data:

```
resampling a 2x4 patch to 1x2
  input [[6, 6, 0, 0], [6, 0, 6, 0]]
  mean  [[4, 2]]   <- codes 4 and 2 never occurred
  mode  [[6, 0]]
```

That is the example demo's output. Averaging turns "major loss next to no loss" into a provisional major loss and a provisional minor loss, both invented.

The example simplifies reprojection to integer resolution ratios in one shared coordinate space, so alignment is a resample plus an offset. It keeps the two properties that matter: no invented categories, and a granule that turns out not to overlap the cell after clipping becomes a no-data band with a note, rather than an error.

## Decision 3: bound memory with an on-disk stack and block windows

Two choices keep peak memory proportional to one block, not one month:

1. **Write each aligned granule straight into one stack on disk.** Production aligned each granule and wrote it directly into a band of a tiled GeoTIFF stack; a code comment records this as about five times faster than writing aligned files and reading them back. The example uses a numpy memmap and processes one granule at a time.
2. **Composite one block window at a time.** Production iterated over the stack's block windows, with the block size chosen per run. The example does the same:

```python
def composite_windowed(stack, block, nodata=NODATA):
    out = np.full(stack.shape[1:], nodata, dtype=np.uint8)
    for rows, cols in iter_windows(out.shape, block):
        out[rows, cols] = composite_pixels(np.asarray(stack[:, rows, cols]), nodata)
    return out
```

The forest-only twin is computed the same way: a 0/1 mask from the public NLCD forest classes (41, 42, 43 and 90) multiplied into the composite block by block. In production this replaced an in-memory multiply. A test checks that the windowed composite equals the whole-array composite for block sizes 1, 3, 7, 16 and 64 on random stacks.

## Decision 4: deterministic keys, background uploads, success markers

Each output lives at `{prefix}/{cell}/{date}/{name}__{cell}__{date}`, so a reader can compute the address without a lookup. A cell with no granules still gets an object at both keys, filled with 255, so "nothing observed" is distinguishable from "not processed yet".

Production uploaded in background threads while the next step computed, and wrote a `success_<stem>.txt` marker after each upload. The pipeline waited for every upload thread before finishing. The example keeps that shape with an `Uploader` used *inside* the cell's scratch directory, so the join happens while the source files still exist:

```python
with tempfile.TemporaryDirectory(prefix=f"cell-{cell.label}-") as tmp:
    with Uploader(store) as uploads:
        ...
        uploads.submit(work / f"{name}.npy", keys[name])
    # __exit__ has joined every upload, and raised if any failed
```

## Where the example goes further

<div class="callout callout-warning"><strong>Reimplementation only</strong><p>The two behaviours below exist only in the example. Production wrote success markers but did not check them before doing work, and a cell's exception propagated out of the cluster map.</p></div>

- **Idempotent skip.** A cell whose outputs both have markers is skipped. The marker is written after the object, and the object is written as `.partial` then renamed, so a crash leaves an object without a marker, which the next run treats as missing.
- **Per-cell isolation.** Each cell runs inside a guard that turns an exception into a `FAILED` report. A deliberately malformed granule in one cell fails that cell; the other five finish:

```
run 1  (2026-05-01 .. 2026-05-31)
  r0c0  written  granules=6
  r0c1  written  granules=6
  r0c2  written  granules=4  [N-2026-05-20: no overlap after clipping, wrote no-data band]
  r1c0  written  granules=4
  r1c1  failed   granules=0  [ValueError: data shape (15, 16) does not match its grid (16, 16)]
  r1c2  empty    granules=0

run 2  (2026-05-01 .. 2026-05-31)
  r0c0  skipped  granules=0
  ...
  r1c1  failed   granules=0  [ValueError: data shape (15, 16) does not match its grid (16, 16)]
  r1c2  skipped  granules=0
```

On the second run every complete cell is skipped and only the failed one is retried.

## Testing

The example has 89 offline tests, run serially with `uv run pytest`. 55 cover the ETL and 34 cover the related freshness package below. The ETL tests concentrate on the rules and the failure paths:

- the priority rule case by case (6 beats 8, 3 beats 5, 6 beats 3, 0 plus no-data is 0, all no-data stays 255);
- mode ties, no-data handling, and mean resampling inventing codes;
- alignment errors: wrong shape, off-lattice origin, non-whole extent, no overlap;
- a store object without a marker counts as incomplete, and deleting one marker forces only that cell to be redone;
- an upload failure marks the cell `FAILED` and leaves no marker, while other cells still finish;
- the scratch directory is gone after a run;
- end-to-end monthly values for the synthetic scripted events.

## Related later work: a per-parcel freshness record

Later I built a separate stage that reads the same family of OPERA layers (status, first-detection date and confidence) from a newer layer pyramid and reduces them to one record per polygon: how much changed, how recently, and how confidently, with a look-back clamped to 1,460 days and confidence tiers at 400 and 1,000. It does not read this ETL's output. The example includes a small reimplementation of it as `change_freshness`, with its own tests, because it exercises the same status semantics. It counts only the confirmed-ongoing codes 3 and 6 and leaves out 7 and 8, which is a simplification.

## Limitations

- The example has no real reprojection, no network and no cloud storage. Its alignment is exact only for integer resolution ratios on one lattice.
- The date window is a plain filter on acquisition time over the trailing 30 days. A granule acquired just outside the window is ignored even if it would change the picture.
- Synthetic clouds are rectangles; real cloud masks are not.

## What I would change, and do next

- **Don't let the forest multiply erase "not observed".** Multiplying by a 0/1 mask turns every non-forest pixel into 0, including no-data. A reader of the forest twin cannot tell "no disturbance" from "not forest" or "not seen". A distinct "not forest" code would be more honest.
- **Check the markers in production.** The marker check already existed but was not called; wiring it in would make reruns cheap.
- **Isolate cell failures in the cluster map**, as the example does, so one bad granule cannot sink a national run.
- **Download once.** Weekly and monthly runs downloaded the same granules separately. A shared download stage keyed by granule would remove the duplication.

## Data credit

Status-code semantics follow the OPERA Level-3 DIST-ALERT product specification. OPERA DIST-ALERT is produced by NASA JPL's OPERA project and distributed by NASA LP DAAC as public data. Forest classes follow the public NLCD legend.
