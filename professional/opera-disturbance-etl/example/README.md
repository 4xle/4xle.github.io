# disturbance-etl

A small, offline reimplementation of a pattern I built in production: turning
many satellite passes of a categorical disturbance raster into **one monthly
map per grid cell**, plus a forest-only twin, written to an object store under
deterministic keys.

The status codes follow the public **NASA/JPL OPERA DIST-ALERT** product
(VEG-DIST-STATUS). Every granule here is synthetic and generated from a seed;
the "object store" is a local directory and the "STAC catalogue" is a Python
list. No real imagery, buckets, credentials or identifiers are included. The
code is written from scratch for this page and is not the production code.

## Run it

```bash
uv sync
uv run pytest                                # offline, serial, under a second
uv run python -m disturbance_etl.demo        # one synthetic month, run twice
```

Demo output, as actually run:

```
resampling a 2x4 patch to 1x2
  input [[6, 6, 0, 0], [6, 0, 6, 0]]
  mean  [[4, 2]]   <- codes 4 and 2 never occurred
  mode  [[6, 0]]

run 1  (2026-05-01 .. 2026-05-31)
  r0c0  written  granules=6
  r0c1  written  granules=6
  r0c2  written  granules=4  [N-2026-05-20: no overlap after clipping, wrote no-data band]
  r1c0  written  granules=4
  r1c1  failed   granules=0  [ValueError: data shape (15, 16) does not match its grid (16, 16)]
  r1c2  empty    granules=0

run 2  (2026-05-01 .. 2026-05-31)
  r0c0  skipped  granules=0
  r0c1  skipped  granules=0
  r0c2  skipped  granules=0
  r1c0  skipped  granules=0
  r1c1  failed   granules=0  [ValueError: data shape (15, 16) does not match its grid (16, 16)]
  r1c2  skipped  granules=0

monthly status codes per written cell (code:pixels)
  r0c0  0:924 6:100
  r0c1  0:894 3:130
  r0c2  0:512 255:512
  r1c0  0:960 1:64
  r1c2  255:1024
```

Reading it:

* **r0c0** is a clear-cut that walks 4 -> 5 -> 6 -> 8 during the month. It
  composites to **6**, not 8, because "confirmed" outranks "finished".
* **r0c1** is a thinning that reaches 3 by month end and composites to **3**.
* **r1c0** is a single first detection (1) that never recurs. It survives as
  1 through the "highest valid code" fallback.
* **r0c2** is half covered by one track; the other half stays no-data. Its
  near-miss granule matched the catalogue footprint but not the data.
* **r1c1** has a deliberately malformed granule. That cell fails, the other
  five still finish, and the failure is reported rather than raised.
* **r1c2** has no granules at all and gets an all-no-data sentinel.
* On run 2 every complete cell is skipped via its success markers; the
  failed cell is retried (and fails again, because its input is still bad).

## Layout

### Stage 1: the monthly composite ETL (`src/disturbance_etl/`)

| Module | Responsibility |
|---|---|
| `grid.py` | Grid specs, **mode** resampling (no-data ignored, ties to the lowest code), categorical-safe alignment onto a reference cell, `NoOverlap` |
| `catalogue.py` | A fake STAC-style search: inclusive datetime filter plus footprint intersection, sorted by time |
| `composite.py` | The per-pixel priority rule, applied one block window at a time |
| `forest.py` | NLCD forest classes 41/42/43/90 to a 0/1 mask; blockwise multiply |
| `store.py` | Deterministic keys, a local object store with `.partial` + rename and success markers, a background `Uploader` that joins before the scratch directory goes |
| `pipeline.py` | One cell end to end; a thread-pool fan-out where each cell's exception becomes that cell's `FAILED` report |
| `synthetic.py` | Six cells, three tracks at 15 / 30 / 60 resolution, scripted events, random cloud gaps |

The composite rule, per pixel:

1. any pass says **6** (confirmed, at least 50 % loss) -> 6
2. else any pass says **3** (confirmed, under 50 % loss) -> 3
3. else the highest valid code seen in the window
4. every pass was no-data -> 255

### Stage 2: a per-parcel freshness record (`src/change_freshness/`)

A separate, later piece of work that reads the same family of OPERA layers
(status, date, confidence) and reduces them to one record per polygon: how
much changed, how recently and how confidently. In production it reads a
different, newer layer pyramid, not stage 1's output, so treat it as related
work rather than a downstream step.

| Module | Responsibility |
|---|---|
| `layers.py` | Raw DIST layers, sentinel handling, reclassification to confirmed / date / confidence |
| `tiers.py` | Raw confidence score to `NONE / LOW / MEDIUM / HIGH` (thresholds 1 / 400 / 1000, as in production) |
| `window.py` | Window start clamped to a 1460-day look-back, as in production |
| `composite.py` | Yearly vintages to one most-recent-change-wins view; missing years are skipped and reported |
| `summary.py` | The per-polygon record: change fraction, tier counts, days since latest, median age |
| `synthetic.py` | Seeded scenes and a numpy polygon rasteriser |

## What is production, and what is only here

| Behaviour | Production | This example |
|---|---|---|
| Mode resampling for categorical alignment | yes | yes (simplified: integer resolution ratios in one coordinate space, no real reprojection) |
| Write each aligned granule straight into one on-disk stack | yes | yes (`numpy` memmap instead of a tiled GeoTIFF) |
| Windowed composite with the 6 > 3 > max rule | yes | yes |
| Empty-cell sentinel written to both keys | yes | yes |
| Blockwise forest-mask multiply | yes | yes |
| Success markers written after each upload | yes | yes |
| **Skip work when markers already exist** | no: the check exists but is not called | yes |
| **One failing cell does not abort the run** | no: a cell's exception propagates out of the cluster map | yes |
| `.partial` + rename before the marker | no | yes |
| Cluster fan-out | a managed Dask cluster | a local thread pool |

## Things I would change

* The forest multiply turns every non-forest pixel into 0, including pixels
  that were no-data. A reader cannot tell "no disturbance" from "not forest"
  or "not observed". A separate "not forest" code would be more honest.
* Weekly and monthly runs download the same granules separately. A shared
  download stage keyed by granule would remove that duplication.
* Stage 2 excludes the finished codes 7 and 8; that is a simplification.

## Data credit

Status-code semantics follow the OPERA Level-3 DIST-ALERT product
specification, produced by NASA JPL's OPERA project and distributed by
NASA LP DAAC. Forest classes follow the public NLCD legend.
