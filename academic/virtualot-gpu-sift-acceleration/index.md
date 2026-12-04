---
layout: project
media: virtualot-gpu-sift-acceleration
title: Making affine SIFT fit on a GPU
track: "Photogrammetry and vision"
summary: "Three changes to an affine SiftGPU: batched GPU warping, memory scheduling that needs about a tenth of the allocation, and block-level Gaussian filtering."
tags: [cuda, gpu, sift, photogrammetry, memory-scheduling, performance]
role: "Author"
period: "PhD, dissertation appendix"
order: 4
---

## The problem

VirtuaLot builds 3D models from photographs, and the first thing it needs from each photograph is a set of keypoints. Plain SIFT struggles when the same place is photographed from very different angles, so the system uses an affine version of the detector. It warps each image through 42 affine transformations, keeps the original, and extracts keypoints from all 43 images.

{% include video.html name="overview" caption="One photo becomes 43 warped images, the original memory layout overruns 24 GB, and a scheduled, batched version fits in about a tenth of the allocation and runs about 15 times faster (design as described in the dissertation)." %}

That multiplies the work by roughly 10 to 13 times compared with standard keypointing. SiftGPU, the fast GPU implementation of Lowe's algorithm, was built for single images on older hardware. Run unchanged on 43 images, its memory layout runs out of space at 720p, even on a card with 24 GB of memory. Appendix A of the dissertation covers the changes that bring the affine version back to the speed of the standard one.

## What was built

Three changes to an affine SiftGPU, aimed at one platform: an nVidia 4090 with 24 GB of memory.

- **GPU affine warping.** The 43 warped images live in one 1D allocation, treated as a vertical stack of equal-sized images with padding. The 42 transformations, six parameters each, make a 252-element array that sits in fast shared memory on modern hardware.
- **Memory scheduling.** The original layout gives every scale level about 60 image-sized buffers. The new version computes the total allocation in advance from the image size, as one 1D array, and maps the 2D image buffers into it with pointers.
- **Batched kernels.** Each stage of the pipeline treats the octave levels as a single cube of images, so neighbouring pixel channels sit next to each other and can be read together as `float3` or `int4`. The Gaussian blur loads a large halo of pixels into block-level shared memory once, instead of running a separate separable pass per level.

## How it works

The memory scheduler comes from reading the order in which SIFT uses its buffers. Once the top octave has its allocation, the lower octaves are mapped almost entirely inside it. The pointers for each sub-allocation are collision-checked, so every one has a unique starting address and nothing is overwritten by accident.

The keypoint and descriptor buffers are shared by all octaves. In the design, the write position moves with an atomic access pattern and the range runs backwards from the end of the block, so later octaves cannot overwrite earlier results. An octave that wants to use part of the keypoint region first checks where the write head is. If the head falls inside its region, the octave is remapped near the largest completed lower octave, and event streaming from the earlier octaves gates execution. That lets later octaves start part-way through the previous one.

In the Gaussian stage, one halo load serves every level, horizontal then vertical, and the block writes the result back with two synchronisation barriers and a single kernel call. The original needs 2n kernel calls for n levels. Very large kernels can exceed the shared cache, so a wrapper spills a small part into global memory, which costs a little speed.

## Outcome

The dissertation reports the same results as the original SiftGPU from about 10% of its memory allocation. Phase by phase, the batched kernels measured against the original, cold and hot:

| Phase | Speed-up |
|---|---|
| Gaussian blur | about 2 to 10 times |
| Difference of Gaussians | about 6 to 10 times |
| Keypoint detection | almost 5 times |
| Histograms | about 45 times cold, 92 times hot |
| Orientation | about 10 to 22 times |
| Descriptors | about 22 to 29 times |

Over the whole process, running hot, the average speed-up is 15 times, from about 11,000 microseconds to about 700. Affine keypointing creates 10 to 13 times the data, so this brings the cost back in line with standard keypointing.

## Skills

- CUDA kernel design: shared-memory halos, register budgets, batched access with vector types
- GPU memory planning: liveness analysis of buffers, pointer-mapped sub-allocations, collision checks
- Stream and event ordering to overlap work between pyramid levels
- Performance measurement of cold and hot kernels

## Links

- [Deep dive]({{ '/academic/virtualot-gpu-sift-acceleration/deep-dive/' | relative_url }}): the memory arithmetic, the scheduling rules and the per-phase kernels
- The wider system: [VirtuaLot]({{ '/academic/virtualot/' | relative_url }})
