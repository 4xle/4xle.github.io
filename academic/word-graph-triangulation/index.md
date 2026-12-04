---
layout: project
media: word-graph-triangulation
title: Triangulating huge point sets with words
track: "Spatial data structures"
summary: "An out-of-core partitioning scheme that encodes coordinates as words in a word graph, then triangulates level by level without a global coarse mesh."
tags: [delaunay, triangulation, out-of-core, data-structures, gpu, python]
role: "Author"
period: "PhD, dissertation appendix"
order: 5
---

## The problem

Triangulating hundreds of millions of points does not fit in memory, so the points have to be split into partitions and the results stitched together. The reference method the work started from is Triangulation of Independent Partitions In Parallel, TIPP. It triangulates a random sample of the whole space first to get a coarse mesh, then refines that mesh partition by partition. Its triangles never need zipping together afterwards.

{% include video.html name="overview" caption="TIPP triangulates a coarse mesh first and its neighbours must wait. The word graph names each point with a short word, then triangulates level by level, passing convex hulls up." %}

TIPP has two limits. The partitions are not truly independent, because only those separated by at least one queen-adjacent neighbour can run in parallel and only if they contain points. And it relies on a global coarse triangulation that every sub-division has to carry. Appendix B of the dissertation proposes a way to partition without either.

## What was built

A partitioning structure with the working title **nD-Tree**, which supports triangulation in n dimensions through lexical analysis of coordinates.

- Every coordinate tuple is turned into a string, padded to matching lengths, interleaved across dimensions and encoded as a word of Unicode characters.
- The words go into a word graph. It acts like a kd-tree or quadtree, with a fixed maximum depth, no balancing after building, and no blow-up from dense clusters of points.
- A triangulation procedure runs over the tree level by level, passing convex hulls upwards, with no global coarse mesh.
- Lookup tables over the encoded words find neighbouring points, including across partition boundaries.

## How it works

Each level of the word graph is a recursive hyper-cube tessellation. A 2D table of ten by ten cells, in numeric and in encoded form, serves as the lookup for neighbours. A point on the outer edge of a cell needs a second check: a copy of its word is shifted as if it lay on the neighbouring partition's boundary or corner. The distance to the real point and the distance to the simulated one are combined, which gives correct distances to every candidate neighbour.

Triangulation then runs per partition. If a partition has fewer than three points it returns them as loose points. Otherwise it triangulates, finds the convex hull, writes the interior triangles to disk and returns the hull geometry, hull triangles and points. At the next level up, the hull triangles from the sub-domains are triangulated together as if the hull geometry did not exist. Triangles whose centroid lies inside an existing hull can be dropped, and the new hull is passed up until the root is reached.

## Outcome

Appendix B is a proposal. It names the next improvements: apply the neighbour test used for single points to the merging of hulls, which removes the centroid test; and use the AREPO triangulation method with the nD-Tree in place of a quadtree, computing triangulations from index lists on a GPU across all levels at once.

It is also the precursor to the professional work on [spatial word skeletons]({{ '/professional/spatial-word-skeletons/' | relative_url }}). The interleaved-digit word that names a point here, and the fixed-depth tree of words above it, became the compact text summaries of geometry that tool gives to language-model agents.

## Skills

- Spatial data structures: quadtrees, kd-trees, word graphs, space-filling-curve orderings
- Out-of-core and partitioned algorithm design for very large point sets
- Delaunay and convex-hull computation, including on GPUs with RAPIDS
- Algorithm analysis, including finding what a published method does not guarantee

## Links

- [Deep dive]({{ '/academic/word-graph-triangulation/deep-dive/' | relative_url }}): the encoding, the neighbour tables and the level-by-level merge
