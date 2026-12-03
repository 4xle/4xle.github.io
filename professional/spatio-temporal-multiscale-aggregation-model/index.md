---
layout: project
title: Spatio-temporal multiscale aggregation model
track: "Geospatial & data"
summary: "Rolls a monthly pixel-level index up to parcels and owner clusters, then compares each month with earlier years to flag seasonal anomalies."
tags: [python, numpy, geospatial, raster, time-series, aggregation]
role: "Engineered and deployed an SME-conceived model"
order: 6
media: spatio-temporal-multiscale-aggregation-model
---

{% include video.html name="overview" caption="One map a month rolls up from pixels to parcels, and a month that is out of character for the season is flagged." alt="Animated overview: monthly maps stack up, parcels are outlined, their monthly averages draw as lines, and one parcel is flagged as unusually low for the time of year" %}

## The problem

A land-management product needed one plain answer for a landowner: is the land doing better or worse than it usually does at this time of year? The raw material was a map of the whole region each month, with one number per pixel for how favourable conditions were for tree growth. A landowner does not own pixels. They own parcels, often several, so the pixels had to be rolled up twice before the number meant anything. The same idea applies in time: a single month is only meaningful against the same month in earlier years, and a year is a window of twelve such months.

## What I built

A model that aggregates at two scales, in space and in time.

- **Input.** My own generator produced the monthly maps. It turned daily temperature and rainfall into a growth-favourability index for each pixel: warmth measured as growing degree days, rainfall summed over the month, each scored against a seasonal optimum. It also produced a per-pixel average and spread over the previous ten years for each calendar month.
- **Space: pixel to parcel to cluster.** For one owner's cluster of parcels, the service took the average for the month, the historical average and the historical spread, and combined them weighted by how many valid pixels each parcel contributed. The result was one z-score per owner per month, not one per parcel.
- **Time: month to 12-month window.** A 1-month assessment compares this month with the same calendar month in earlier years. A 12-month assessment is that same calculation repeated over the trailing year, so the two cannot disagree.
- **Scheduling.** A monthly job targeted the previous month, with retries. A separate script queued backfills of 1-month or 12-month assessments for existing owners.

The statistical model was conceived by a subject-matter expert. My part was working with them to take the model they envisioned and turn it into a deployed, scheduled service: I wrote the index generator, the assessment code and the scheduled job. The modelling choices are theirs; the engineering is mine.

## How it works

1. Each monthly map is scored per pixel from temperature and rainfall.
2. For each parcel, the service reads the average of the current-month pixels, of the historical-average pixels and of the historical-spread pixels, ignoring pixels without data.
3. Parcels in one cluster are combined into a single average using valid-pixel counts as weights.
4. The z-score is the current value minus the historical average, divided by the historical spread.
5. The score is rescaled and clamped to a fixed range, so one extreme month cannot dominate a chart.
6. The 12-month view runs steps 2 to 5 for each of the last twelve months.

## What the public example adds

The production code is not public, so the example in this repository is a clean reimplementation of the idea on synthetic data. It goes further than production did, and I label that clearly. It adds a manifest of which months are complete, fingerprints so a rerun skips finished work, checkpoints so a backfill can be stopped and restarted, a ledger-driven scheduler that waits for late data, and typed statuses for months that cannot be scored. These are what I would add to the production design, informed by its weak points. The [deep dive]({{ '/professional/spatio-temporal-multiscale-aggregation-model/deep-dive/' | relative_url }}) separates the two throughout.

The example runs 104 months for 4 parcels in well under a second. A rerun computes nothing and skips all 416 parcel-months. Both figures were measured on the example.

## Skills demonstrated

- Multiscale aggregation: valid-pixel weighting from pixels to parcels to clusters
- Seasonal anomaly scoring against a same-month baseline
- Raster processing with NumPy: nodata handling, vectorised point-in-polygon masks
- Idempotent, resumable batch design (in the example)
- Honest handling of "no answer" cases, learned from production mistakes

## Links

- [Deep dive]({{ '/professional/spatio-temporal-multiscale-aggregation-model/deep-dive/' | relative_url }}): design, what ran in production versus the example, failures, limits
- Example code: a small Python package with 45 offline tests, in `professional/spatio-temporal-multiscale-aggregation-model/example`
