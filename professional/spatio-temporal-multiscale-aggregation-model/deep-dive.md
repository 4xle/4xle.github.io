---
layout: deep-dive
title: "Deep dive: spatio-temporal multiscale aggregation model"
parent: spatio-temporal-multiscale-aggregation-model
media: spatio-temporal-multiscale-aggregation-model
---

{% include video.html name="internals" caption="The example's five stages: manifest, zonal statistics, checkpoints, assessment and scheduler." alt="Animated walkthrough of the five stages of the example: a manifest that spots an orphan file and a missing month, a pixel mask with a cloud hole and kept zeros, a run killed and resumed, a z-score against earlier Marches, and a scheduler that waits for late data" %}

## Context and constraints

The model answers one question for a landowner: is the land doing better or worse than usual for this time of year? The input is a monthly raster over a large region. I wrote the generator that produced it. For each pixel it summed daily growing degree days (warmth above a base temperature) and daily rainfall over the month, scored each against a seasonal optimum, and multiplied the two scores into an index between 0 and 1. A second step computed, per pixel and calendar month, the average and spread over up to ten prior years.

The aggregation then runs on two axes:

- **Space:** pixel, to parcel, to a cluster of parcels belonging to one owner.
- **Time:** month, to a trailing 12-month window.

Plain month-on-month change is useless here, because every parcel drops each winter. The baseline has to be the same calendar month in earlier years.

<div class="callout callout-note"><strong>Production versus the example</strong><p>This page covers two things and keeps them apart. <em>Production</em> is what I built and ran, implementing a model a subject-matter expert had designed (I worked with them to get it deployed): the index generator, a service that computed one valid-pixel-weighted z-score per owner cluster per month from precomputed average and spread rasters, a 12-month view, a monthly scheduled job with retries, and a one-off backfill script. <em>The example</em> is a public reimplementation on synthetic data in <code>professional/spatio-temporal-multiscale-aggregation-model/example</code>. It adds a manifest, fingerprints, checkpoints, a ledger scheduler and typed statuses. Production did not have those. Where a section describes the example, it says so.</p></div>

## What ran in production

### Aggregating over space

For each parcel in an owner's cluster the service read three means from the raster store: the current month, the historical average and the historical spread. Each came with a count of valid pixels. It used the current month's valid-pixel count as the parcel's weight and summed weighted means across the cluster:

```
cluster_avg    = sum(parcel_avg    * w) / sum(w)
cluster_spread = sum(parcel_spread * w) / sum(w)
cluster_now    = sum(parcel_now    * w) / sum(w)
z = (cluster_now - cluster_avg) / cluster_spread
```

Weighting by valid pixels means a cloud-free large parcel counts for more than a small or mostly masked one. The spread here is an average of per-pixel spreads, which is not the spread of the parcel mean. That is a simplification, discussed under limitations. The final score is rescaled and clamped to a fixed range.

### Aggregating over time

The 12-month view calls the single-month calculation for each of the last twelve months, three at a time on a thread pool, and returns the results in calendar order.

### Scheduling and backfill

A monthly cron-style job queued the previous month's update for every owner, with three retries. A separate script queued 1-month or 12-month assessments for existing owners. It was a one-shot tool, not a resumable system.

### Lessons from production

<div class="callout callout-story"><strong>Zero meant three things, and I put them there</strong><p>Two of my early fixes encoded absence as a number. When no pixel had valid data, I made the function return 0 so the series stayed continuous. When the historical spread was 0, I set the z-score to 0 to avoid dividing by zero. Each fix was a small, local, reasonable change. Together they meant a score of 0 could be "exactly typical", "fully clouded" or "no variation to compare against", and downstream these all looked like a healthy month. I did not remove them in production. The example is where I fixed the design: absence is a typed status and never a number.</p></div>

I also hit an ordering bug. The first version of the 12-month view collected results as the thread pool finished them, so months could come back out of order. The fix keyed each result by its (year, month) and sorted by calendar order, never by completion order.

## What the example adds

The example uses a local directory as the object store and generates synthetic rasters: seasonality, a lake of valid zeros, cloud gaps and one parcel with a deliberate disturbance. Everything below is in the example, not in production.

### Design decisions in the example


#### A manifest, not a directory listing at each step

Every stage needs to know which months exist. Listing the store from inside each stage is cheap, but it fails in a subtle way: a stage can see a raster whose sidecar has not landed yet, or a stray file with a mismatched name. The manifest is built once per run. It pairs the `.npy` with its `.json` sidecar, reports anything unpaired as an orphan, and fingerprints the pair:

```python
for month in sorted(pairs):
    found = pairs[month]
    match sorted(found):
        case ["json", "npy"]:
            stamp = fingerprint(bucket.get(found["npy"]), bucket.get(found["json"]))
            entries.append(
                MonthEntry(month=month, data_key=found["npy"], fingerprint=stamp)
            )
        case _:
            orphans.extend(found.values())
```

*Rejected:* trusting object timestamps to detect changes. If a provider re-publishes a corrected month, the timestamp tells you that something happened. It does not tell you whether the contents differ, and copies between stores reset it anyway.

#### The result is the checkpoint

The obvious way to make a backfill resumable is a progress file: "done through 2019-07". I rejected it because a progress file can disagree with the data. It may say done when a write failed, or say not done when the work had completed. In this design, each (parcel, month) result records the fingerprint of the raster it was computed from. Before computing, the backfill asks one question: does the stored result match the raster the manifest lists now?

```python
todo = [
    p for p in parcels
    if results.source_of(p.parcel_id, month) != entry.fingerprint
]
report.skipped += len(parcels) - len(todo)
```

This one rule covers four cases: a fresh run, a run that was killed half-way, a newly added parcel, and a re-published month. Nothing else has to be kept consistent. The backfill also re-reads the raster and checks its fingerprint again. If the file changed between building the manifest and reading it, the month is marked as failed rather than stamped with a fingerprint that no longer matches.

#### Nodata is a sentinel, never zero

The raster format stores nodata as `-9999` in the sidecar. The valid-pixel mask is defined against that sentinel and nothing else:

```python
selected = raster.values[mask & raster.valid()].astype(np.float64)
covered = int(mask.sum())
match selected.size:
    case 0:
        return ZonalStats(covered_pixels=covered, valid_pixels=0, mean=None, std=None)
    case valid:
        return ZonalStats(
            covered_pixels=covered,
            valid_pixels=int(valid),
            mean=float(selected.mean()),
            std=float(selected.std()),
        )
```

Both `covered_pixels` and `valid_pixels` are kept. Their ratio tells you whether a month's mean rests on the whole parcel or on a cloud-free sliver. That ratio matters more than the mean whenever someone asks why a month looks strange.

*Rejected:* NaN as the in-memory nodata value. It works until a NumPy reduction without a `nan`-prefix spreads it into every statistic. An explicit boolean mask is harder to misuse.

#### Pixel-centre masks, computed once

A parcel becomes a mask by testing which pixel centres fall inside it, using an even-odd ray cast vectorised over the whole grid. Holes are subtracted and the parts of a multipart parcel are unioned. Masks are cached per (parcel, grid), because the grid rarely changes and building the mask is the expensive step.

*Rejected:* area-weighted partial pixels. They are more accurate along edges, but they cost much more and need a geometry library. At the parcel sizes involved, the difference sat well inside month-to-month noise. That trade-off appears again under limitations below.

#### Typed non-answers

An assessment compares a month with the same calendar month in *strictly earlier* years, and needs at least three of them:

```python
match (value, years):
    case (None, _):
        return Assessment(month, Status.NO_DATA, None, None, None, years, None, None)
    case (_, n) if n < MIN_BASELINE_YEARS:
        return Assessment(month, Status.INSUFFICIENT_HISTORY, value, None, None, years, None, None)
    case _:
        mean = statistics.fmean(history)
        std = statistics.stdev(history)
        match std:
            case s if s < _FLAT:
                return Assessment(month, Status.FLAT_BASELINE, value, mean, std, years, None, None)
            case _:
                z = max(-Z_LIMIT, min(Z_LIMIT, (value - mean) / std))
```

Looking only backwards means re-running history gives identical answers: adding 2024 never changes what 2019 said. The z-score is clamped to ±4 so that one freak value cannot dominate a chart. It is then mapped to five plain-English bands, from "well below normal" to "well above normal". The 12-month assessment is just the 1-month assessment run over the trailing twelve months, so the two can never disagree.

The result is the design I would have wanted in production: a missing month, a short history and a flat baseline are three different statuses, and none of them produces a z-score.

#### A scheduler that never skips a hole

The monthly tick targets the previous full month. It does not process "everything that exists". It walks forward from a ledger's high-water mark and stops at the first month that is not yet published:

```python
for month in month_range(completed.shift(1), target):
    match manifest.get(month):
        case None:
            break  # keep the ledger contiguous: never skip over a hole
        case _:
            ready.append(month)
```

Then it processes the ready months in order and moves the ledger forward only after each month succeeds. If one fails, the ledger stays at the last good month and the next tick retries. Four outcomes are possible: `RUN`, `WAITING` (the next month has not been published), `UP_TO_DATE`, and `NEEDS_BACKFILL` (no history yet, so the monthly path refuses to fake one).

*Rejected:* a fixed "run for last month" cron with no ledger. That is what production used. It works until the provider is late or a run fails past its retries, and then that month is never revisited without someone noticing.

## Testing strategy

The example has 45 offline tests, which run in a few seconds (measured on the example in this repo). They sit in three layers:

- **Unit tests for every rule that has bitten:**
  - zeros inside a lake count towards the mean;
  - a hole is excluded;
  - a multipart parcel unions its parts;
  - a sidecar-less raster is reported as an orphan, not processed;
  - each non-OK status has a `None` z-score.
- **Property-style tests of the checkpoint:**
  - interrupt a backfill part-way and resume it: the output is identical to an uninterrupted run;
  - rerun a finished backfill: nothing is computed;
  - re-publish one month: only that month's cells are recomputed;
  - swap a raster after the manifest was built: the month is refused, not stamped.
- **Scheduler tests driven by an injected date:**
  - a tick before publication waits;
  - a tick after publication runs and advances the ledger by one;
  - a failure in the middle of a catch-up leaves the ledger at the last good month.

The synthetic generator is seeded, so every test builds the same bucket. It adds a shared weather signal across parcels each year. That stops normal parcels from being flagged just because the synthetic years were too regular, and it means the parcel with the planted disturbance has the lowest z-score in every month after the event, which one test asserts. It is not the only parcel the demo marks as low: noise and the cloud patches push other parcels below -2 in some months, so the demo output is a reminder that a single threshold produces false positives.

## Limitations and threat model

- **Averaging the spread is an approximation (production).** Averaging per-pixel standard deviations is not the standard deviation of a parcel mean. It is simple and stable, but it does not give a calibrated probability.
- **Zero-valued fallbacks (production).** Production still returns 0 for no valid pixels and for a zero spread. The typed statuses exist only in the example.

- **Edges are approximate.** Pixel-centre masks miss or over-count boundary pixels. For a parcel only a few pixels wide, that error can be larger than the signal.
- **A regional dip looks like a local one.** A drought pulls down every parcel in a region, and each is flagged against its own history. The assessment cannot tell "this parcel is in trouble" from "this year is bad everywhere".
- **Three years is a thin baseline.** The minimum keeps new parcels useful, but a standard deviation from three points is unstable. The `baseline_years` field is in the output so that consumers can weigh it.
- **Trust in upstream.** The example checks that the files are complete and consistent, not that they are correct. A mis-scaled month, or a generator bug, will produce confident, wrong anomalies. The fingerprint at least makes it possible to find and recompute exactly what that month touched once a correction lands.
- **Sequential by design.** The example runs one month at a time. Parallelising is straightforward, but the order results are written in must not depend on which worker finishes first. Production did parallelise across months with a small thread pool, and the ordering bug above is the cost of getting that wrong. Results should be keyed by what they are, here the (year, month), and never by position or completion order.
- **No access control in the example.** The local bucket is a directory. A real deployment relies on the object store's permissions, with read access to the index prefix and write access only to the results prefix.

## What I would do next

- **Bring the example's design into production.** Typed statuses, fingerprinted checkpoints and a ledger scheduler would replace the zero fallbacks and the fixed monthly cron.

- **Compare each parcel with its neighbours.** Subtracting the median anomaly of nearby parcels would remove the shared regional signal. It would turn "below normal" into "below normal *and* below its neighbours", which is the question users were really asking.
- **Weight edge pixels.** Use area-weighted coverage for small parcels only, where pixel-centre error matters, and keep the cheap path for the rest.
- **Publish coverage alongside the score.** The valid-to-covered ratio is already computed. Showing it next to every flag would let a reader dismiss a "well below normal" that rests on 12% of the parcel.
- **Check the data, not just the files.** A cheap check against the regional distribution of the previous month would catch a mis-scaled upstream month before it turns into a hundred false flags.
