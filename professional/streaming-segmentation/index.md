---
layout: project
title: Segmenting rasters larger than memory
track: "Geospatial & data"
summary: "Out-of-core graph segmentation: edges spilled to Parquet, one global merge, a streaming union-find, and output that stayed within a negligible distance of the original."
tags: [python, numba, numpy, parquet, geospatial, algorithms, performance]
role: "Designed and built"
order: 3
media: streaming-segmentation
---

{% include video.html name="overview" caption="Read a strip, sort its edges to disk, merge one sorted list, join regions, smooth the labels." alt="Animated overview of a raster being scanned in strips, its edges sorted to disk and merged, regions joining, and a majority filter smoothing the result" %}

## The problem

A geospatial pipeline split large aerial rasters into homogeneous regions with Felzenszwalb's graph segmentation, using the stock scikit-image implementation. Segmentation was the slowest stage by a wide margin, at 60 to 90% of the pipeline's runtime, and it held the whole graph in memory. Every pixel contributes about four edges, and the edges have to be sorted, so peak memory grew far faster than the raster. The largest inputs ran out of memory and crashed.

Cutting the raster into tiles is the usual fix, and it is wrong here. Felzenszwalb merges regions in global order of edge weight, so a tile cannot know about the cheaper edges in its neighbour. Regions that cross a tile seam are split, and boundaries appear where the image has none.

## What I built

A replacement segmenter in Python and Numba with two modes that give the same answer:

- **In memory**, for small rasters: a fused Numba implementation that was 3.58 times faster than the stock one on a 1024 by 1024 raster (3.9 s down to 1.1 s), with lower peak memory.
- **Streaming**, used above one megapixel: the raster is read in strips, the edges are spilled to disk and sorted out of core, and peak memory drops by roughly four to five times. The output was not bit-identical to the stock version: it differed slightly, as described below.

It also replaced the median filter that cleaned up the labels with a majority (mode) filter, which is both correct for labels and 3 to 5 times faster.

## How it works

Each strip builds the edges whose upper or left pixel it owns and spills them to Parquet. The edges then have to be consumed in one global weight order by a union-find, which is the one structure kept for the whole raster and which applies Felzenszwalb's merge rule.

The shipped pipeline did that ordering with a global out-of-core sort over the spilled edges, first a Polars sort and later an on-disk weight-range bucket sort. The public example is a from-scratch reimplementation and makes a different choice: each strip's run is sorted in memory, and a batched k-way merge reads one small batch from each run, emitting only the edges that are certainly next. That merge, and the packed (weight, edge id) sort key it uses, are the example's own design, not the production mechanism.

<div class="callout callout-note"><strong>Slight differences from the original</strong><p>In the production work, the optimised output was not bit-identical to the original stock implementation. The differences were negligible for the downstream use but present, and were accepted knowingly. The size of the difference was not measured or recorded here. The public example below is a separate reimplementation that is bit-identical to its own in-memory reference, and that guarantee belongs to the example only. The deep dive has a <a href="{{ '/professional/streaming-segmentation/deep-dive/' | relative_url }}">section on the differences</a>.</p></div>

In the example, exactness comes from a few rules. Every edge has exactly one owner. The blur reads a halo of real neighbouring rows. Equal weights are ordered by an edge id that does not depend on how the raster was cut; the shipped pipeline got the same effect from a stable sort over input order. The merge never emits an edge out of order.

## Outcome

The largest rasters, which used to run out of memory, now complete. In the first streaming version the global edge sort was what dominated peak memory, at about 4.1 to 4.8 GB for 17.5 to 22 megapixel rasters. Replacing it with a weight-bucketed on-disk sort brought a 17.6 megapixel raster to roughly 1.1 to 1.3 GB (figures from the project's own measurements, not reproduced in the example).

The public example reproduces the streaming design from scratch on synthetic data, with the k-way merge in place of the production sort. The union-find still costs 20 bytes per pixel, so memory is not independent of raster size: the edges are bounded, the labels are not. On a 4096 by 4096 raster, streaming peaked about 5.7 times lower than in-memory (424 MiB against 2,415 MiB above baseline), took 8% longer, and produced identical labels (measured on the example in this repo; this identity is a property of the example, not of the production port).

The [deep dive]({{ '/professional/streaming-segmentation/deep-dive/' | relative_url }}) covers the seam failures, the merge watermark, and why a median filter is the wrong tool for labels.

## Skills

- External-memory algorithms: run generation, k-way merge, and bounded working sets
- Numba kernels for union-find and parallel neighbourhood filters
- Reasoning about equivalence: total orders, ownership rules, and halo widths
- Benchmarking memory honestly: per-process RSS, warmed baselines, and output hashes

## Links

- [Deep dive]({{ '/professional/streaming-segmentation/deep-dive/' | relative_url }}): the design, the seam bugs it avoids, limits and threat model
- Example code: a Python package with 74 offline tests and a benchmark, in `professional/streaming-segmentation/example`
