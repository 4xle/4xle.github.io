---
layout: project
title: Monthly disturbance maps from satellite alerts
track: "Geospatial & data"
summary: "An ETL that turns a month of OPERA satellite disturbance passes into one map per grid cell, without inventing categories or running out of memory."
tags: [python, geospatial, remote-sensing, raster, etl, dask]
role: "Rewrote and extended"
order: 5
media: opera-disturbance-etl
---

{% include video.html name="overview" caption="Many overlapping passes in, one monthly map per grid cell out, plus a forest-only twin." alt="Animated overview: satellite passes of different sizes land on a grid cell, collapse into one monthly status map, and a forest mask produces a second, forest-only map" %}

## The problem

NASA's **OPERA DIST-ALERT** product is public data: a 30 m map of vegetation disturbance, rebuilt from Landsat and Sentinel-2 imagery as new passes arrive. Each pixel carries a status code that tracks an alert through its life: first seen, provisional, confirmed, finished, for losses under or over 50 % of vegetation cover.

That is a stream of overlapping granules, each with its own footprint, projection and cloud gaps. What the rest of the system wanted was simpler: **one map per grid cell per month**, on a fixed grid, at a predictable address, plus a version restricted to forest.

## What I did

An existing weekly pipeline already fetched recent granules, fanned out over a national grid of cells on a cluster, wrote a placeholder for cells with no data and masked the result to forest. I rewrote it and extended it to produce monthly composites:

- **A categorical composite rule.** Within the month, a confirmed loss of 50 % or more wins, then a confirmed smaller loss, then the highest status seen. All-cloud pixels stay "no data".
- **Alignment that cannot invent categories.** Granules are resampled with the *mode* of each block, never an average. Averaging the codes 6 and 0 gives 3, a status that never happened.
- **Memory-bounded processing.** Each aligned granule goes straight into one on-disk stack, and the composite and the forest mask are computed one block at a time.
- **Predictable outputs.** Every cell and month has a deterministic key, uploads run in the background while the next step computes, and each upload writes a success marker.

## How it works

1. Search the catalogue for the trailing 30 days over a grid cell.
2. With nothing found, write an all-no-data placeholder to both outputs.
3. Otherwise download, align each granule onto the cell's grid with mode resampling, and stack.
4. Composite the stack block by block with the priority rule.
5. Multiply by a forest mask from public NLCD land cover, block by block, for the forest-only twin.
6. Upload both, each followed by its success marker.

In production this ran per cell across a 30-worker Dask cluster, each worker with 16 GiB of memory.

## The example in this repo

A from-scratch, offline reimplementation on synthetic data, with no cloud services: a fake catalogue, a local directory as the object store, and six grid cells. It reproduces the steps above and adds two things production did not have: it **skips cells whose success markers already exist**, and **one bad cell is reported without stopping the rest**. The demo's run includes a deliberately malformed granule to prove it.

## Skills demonstrated

- Categorical raster processing: mode resampling, no-data handling, priority rules over alert lifecycles
- Keeping memory bounded on large rasters with windowed reads and on-disk stacks
- ETL plumbing: deterministic keys, success markers, background uploads that finish before cleanup
- Reading a public data product's specification closely and encoding its semantics

## Links

- [Deep dive]({{ '/professional/opera-disturbance-etl/deep-dive/' | relative_url }}): the composite rule, alignment, memory, the object store, what is production versus reimplementation-only, and what I would change
- Example code: a numpy-only package with 89 offline tests, in `professional/opera-disturbance-etl/example`
- Data credit: OPERA DIST-ALERT is produced by NASA JPL's OPERA project and distributed by NASA LP DAAC. Forest classes follow the public NLCD legend.
