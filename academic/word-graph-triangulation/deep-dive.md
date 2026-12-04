---
layout: deep-dive
media: word-graph-triangulation
title: "Triangulating huge point sets with words: deep dive"
parent: word-graph-triangulation
---

{% include video.html name="internals" caption="From TIPP, to coordinates as words, to neighbour tables and the level-by-level hull merge. The animation is schematic: point layouts are illustrative." %}

## Context and constraints

The starting point is TIPP, which gets good parallelism with no merge phase at the end. A coarse Delaunay triangulation of a random sample from each partition covers the whole space. A worker handling one partition does five things:

1. Find the coarse triangles that intersect the partition.
2. Run incremental Bowyer-Watson triangulation with those triangles and the partition's remaining points.
3. Find which triangles cross the partition boundary, using each triangle's smallest enclosing circle.
4. Write the triangles that do not cross it to disk.
5. Keep the others in memory for other partitions to use.

The coarse triangulation is refined continuously, and the gaps between partitions fill in as interiors are written out. Partitions can also be sub-divided and recombined into the root-level triangulation.

## Design decisions

### The name overstates the independence

Picture the partitions as a Manhattan grid. Only cells separated by at least one queen-adjacent neighbour can be processed in parallel, and only if they hold points. So TIPP is a well-scheduled method rather than a truly independent one. Real independence means a partition is processed with no dependency on its neighbours and no way to affect them when run in parallel with them. The nD-Tree is meant to provide that.

### Building the tree

The recipe is mechanical:

1. Turn each n-dimensional coordinate tuple into a string.
2. Find the longest whole-number part and the longest fractional part, per dimension.
3. Pad the shorter numbers on each side to match.
4. Interleave the coordinate strings, then cut the result into pieces of length d, the number of dimensions.
5. Read each piece as a number and replace it with its Unicode character. The characters make a word for the tuple.
6. Add the word to a word graph.

The graph partitions like a kd-tree or quadtree. It has a fixed maximum depth and needs no rebalancing after the build. Dense clusters cannot balloon, because it splits on what are effectively n-dimensional hyper-planes.

### Neighbour lookup

Each depth is a recursive hyper-cube tessellation, with points aggregated under each level. For two dimensions the lookup is a ten by ten table of cells. The encoded version is the same table with each pair of digits replaced by its character, laid out by spatial relationship.

<div class="callout callout-note"><strong>Edges and corners</strong><p>A point on the outer edge of the structure has neighbours it cannot see in its own table. For these, the encoded word is copied and manipulated as if it lay on the boundary, or at the corner of the neighbouring partitions. The same lookup then runs in the other partitions. Real and simulated distances are combined, so every candidate neighbour has a correct distance.</p></div>

This frees recursion from a fixed number of levels. Depth adjusts to what the tree needs as the search moves upwards for neighbouring points, and no global coarse triangulation has to be passed to each sub-division.

### Triangulation by levels

At the lowest level, each partition does this:

1. Load the points under the partition. With fewer than three, return them as loose points.
2. Triangulate them and find the points of the convex hull.
3. Keep the triangles that touch the hull, write the interior triangles to disk.
4. Return the hull geometry, its triangles and its points.

When the lowest partitions are done, the levels above work like this:

1. Take the hull triangles passed up from the sub-domains.
2. Triangulate any loose points against the nearest returned collection, using the lookup table.
3. Triangulate all the hull points together, as if the hull geometry did not exist.
4. Compute each triangle's centroid and test it against the existing hull geometries.
5. Drop triangles with a centroid inside a hull.
6. Find the new hull with its triangles and points, and pass them up. Repeat to the root.

Convex hulls and triangulations can be computed in parallel with existing libraries, which makes the method convenient.

## Limitations and what could change

- The centroid test exists only because hull triangulations are merged with no neighbour check. Applying the second neighbour test to hull points from different sub-domains would remove the centroid computation and the geometry tests.
- The AREPO method could replace the quadtree-style step. With the nD-Tree, index lists on a GPU could triangulate points en masse at every recursion level at once. That would use the scale of GPUs much better.
- The encoding as described works on padded numeric strings, so precision and dimension count are fixed per data set.
- The dissertation corrects a point about TIPP, its independence, and proposes the fix. It does not run a head-to-head against TIPP.
