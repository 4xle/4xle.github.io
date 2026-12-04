---
layout: deep-dive
media: virtualot-gpu-sift-acceleration
title: "Making affine SIFT fit on a GPU: deep dive"
parent: virtualot-gpu-sift-acceleration
---

{% include video.html name="internals" caption="Unnarrated walkthrough of the design: the warp stack, the original memory layout, scheduling into one allocation, the backwards keypoint buffer, the cube layout, the halo Gaussian, and the per-phase results." %}

## Context and constraints

The work targets one machine, an nVidia 4090 with 24 GB of memory, and the changes are written to use that card well. Some of them carry over to smaller cards, but no effort was made to keep them general.

It also covers only the affine path. Standard SiftGPU stays as it was. Related work on speeding up SiftGPU exists, and none of it was designed for the volume that affine keypointing creates. The changes could be combined with it, but not without real effort.

## Design decisions

### One stack for the warps

The 43 warped images go into a single 1D buffer, a vertical stack of equal-sized 2D images with padding to keep them consistent. The 42 warps take six parameters each, so the parameter array has 252 elements. On older hardware that array competes with the Gaussian kernels for shared memory, since large kernels can be big. On a modern card there is room for both.

### Where the original SiftGPU spends its memory

For n scale levels, the original gives each level two buffers, called image strides. The default six levels need 12 strides at the starting image size, and the same again for each reduced size. Most of the allocation is in the top level, so the analysis considers that one alone.

The top level also holds the difference-of-Gaussian buffers, which come in three channels. The keypoint data takes four strides per level, over n minus 3 levels. The gradient orientations take two strides per keypoint layer. The histogram takes nearly two strides, rounded up, and image masking takes two more. The dissertation puts the total at about 60 strides per scale level at the original image size, a mix of floating-point and integer values. The total for a given image size is fixed.

At 720p, 43 images at this layout overrun 24 GB.

### Scheduling instead of allocating

Looking at when each buffer is live, the same results come from about 10% of the original allocation. The scheduler works in a fixed order:

1. Compute the whole allocation up front as a 1D array sized from the image.
2. Map pointers into it for the 2D strides of the top octave and the keypoints.
3. Map each following octave inside the top-octave allocation, almost entirely, with collision checks so every pointer has a unique start.

Per octave the pipeline order is the same as before. The base image goes into the first Gaussian buffer. Gaussian convolutions run in batch, horizontally into assist buffers and then vertically back. The difference of Gaussians is computed in batch. Keypoint detection scans each triplet of difference images, and the image that starts the next octave is reassigned to the first primary buffer. After detection there are no more scheduling steps, but orientations and histograms are still needed, so for the top octave the next octave cannot start yet. For lower octaves that wait does not apply, because their memory is separate, and they can start part-way through the previous one.

### Keypoint buffers that run backwards

All octaves share the keypoint and descriptor buffers. The write position is advanced atomically and the range is reversed, so values go to the end of the block first and later octaves cannot overwrite them. An octave that would use part of those strides checks the position of the write head first. If the head is inside the octave's assigned region, the region is remapped to start near the largest lower octave that has finished, and events from the earlier octaves gate its start. Together with kernel streams this lets the GPU scheduler arrange the work as each octave's inputs appear.

### Treating levels as a cube

Every stage can treat the octave levels as one multi-dimensional cube of images in global memory. Channels for a pixel then sit next to each other, so a thread can read several at once with `float3` or `int4`. The Gaussian blur, difference of Gaussians, keypoint detection, histogram, orientation and descriptor stages are all rewritten in this form.

### A Gaussian blur from one halo load

The original runs two separable convolutions on separate buffers, for every level. A large halo is loaded around each thread block into shared memory with a strided pattern. The halo is big enough that every level, horizontal then vertical, can be applied inside the block, and the result goes back to the cube with two synchronisation barriers and one kernel call. The original takes 2n kernel calls for n levels. Neighbouring blocks load overlapping halos, which is wasteful, but each block loads once rather than n times. The technique resembles an older Gaussian method, and newer methods could probably improve on it. Its advantage is that it uses the larger shared cache on modern hardware.

<div class="callout callout-note"><strong>When the kernel does not fit</strong><p>Very large Gaussian kernels can exceed the shared cache. A wrapper class can spill into a small amount of global memory so that filtering is still complete. It costs a little performance, and it is the only case where the batched blur gives up some of its gain.</p></div>

## Results

All numbers are from the dissertation, comparing the batched kernels with the original on the same hardware, cold and hot.

- Gaussian blur: about 2 to 10 times faster, depending on whether the kernel is cold or hot.
- Difference of Gaussians: about 6 to 10 times faster. Keypoint detection: almost 5 times.
- Histograms: about 45 times faster cold and 92 times hot, reaching double-digit microsecond execution.
- Orientation: about 10 to 22 times. Descriptors: about 22 to 29 times.
- Whole process, hot: an average 15 times faster, from about 11,000 microseconds to about 700.

Affine keypointing produces roughly 10 to 13 times the data of standard keypointing, with a matching increase in processing time. Microsecond gains matter at that volume.

## Limitations and what could change

- The changes are tuned to a single card. The scheduling was not tested on others.
- The memory figure of about 10% is relative to the original allocation, as described in the dissertation.
- The Gaussian blur technique is an older one adapted to modern caches. A more recent method would probably do better.
- The work covers affine keypointing and does not fold in the other published SiftGPU improvements.
