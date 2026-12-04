---
layout: deep-dive
media: cvgl-camera-resection-evaluation
title: "Camera resection as cross-view geo-localisation: deep dive"
parent: cvgl-camera-resection-evaluation
---

{% include video.html name="internals" caption="The pipeline step by step: affine keypoints, colour labels, neighbourhood matching, resection, and the results with their limits. Silent animation." %}

## Context and constraints

Cross-view geo-localisation covers several levels of answer: whether two images show the same scene, where the ground image was taken, and, most demanding, both position and heading. This work targets the last. The constraint that defines it is that nothing is known in advance about the terrestrial camera. The nadir image is known to face straight down, which makes this an easier problem than matching two unknown orientations, but the viewpoint change is still 70 to 90 degrees.

Three inputs were allowed: a terrestrial image, a nadir image and a digital surface model. That rules out dense image collections, which is the advantage monoplotting has over structure from motion. It also needs no retraining phase when a place changes, which is the advantage over a trained network. The cost is that everything depends on how good the initial 2D to 3D correspondences are.

The datasets cover three conditions. Mapillary Metropolis is urban: a 7.5 cm orthophoto, a surface model built from merged aerial and terrestrial LiDAR, and panoramas warped into four perspective views. Campus is hybrid: a Ladybug 5 camera, with an orthophoto at 4.23 cm and a surface model at 8.5 cm, produced from drone imagery. Wetlands is natural and synthetic: the terrestrial views are rendered in Blender from a terrain model, 70 degrees off nadir and 3 m above the ground. Each dataset has 25 test images.

## Design decisions

### Affine keypoints, accepting the cost

Plain keypoint matching fails at this tilt, so the pipeline uses affine keypointing, which warps each image through 42 transformations, detects keypoints in each and maps them back. It produces at least ten times as many keypoints. That is the point of using it, and also the cost: every later stage then handles an order of magnitude more data. Much of the engineering went into making the later stages cope with that volume.

### Colour labels from a hand-defined quantisation

Pixels are binned by hand-set thresholds in HSV space rather than clustering. Saturation and value thresholds separate coloured from grey pixels. Colours then fall into seven bins, skewed slightly to keep green apart from the blue and yellow around it, and greys fall into four bins for black, dark grey, light grey and white.

Hand-set bins have a practical advantage. Both images are assigned to the same fixed classes, so there is no need to reconcile two separately learned colour palettes between a camera sensor and an averaged orthophoto. A red surface in sun and in shadow lands in the same bin. The labels also act as a grouping filter: keypoints only compete with keypoints of the same colour.

<div class="callout callout-story"><strong>The road that changed colour</strong><p>One sample image shows the weakness clearly. The road is classified as red in the terrestrial image and as dark grey in the aerial one. The effect appears for those two labels across all the datasets, which suggests the boundary between them sits where road pixels commonly fall. Because descriptors are only compared within a colour, much of the ground image is unusable for matching in such cases. The same effect also reduces false matches elsewhere. It is treated as a trade-off in the design, not a bug.</p></div>

### Neighbourhoods as the matching unit

Triangulation methods for matching normally validate direct matches by checking spatial rules, and those rules reject too much when the view changes this much. Instead, every keypoint becomes a collection of itself and the keypoints it is linked to in the triangulation. The first pass is a ratio test with threshold 0.95, keeping up to ten candidates per keypoint. That is loose on purpose.

Candidates are then ranked by comparing neighbourhoods. When two collections have the same number of neighbours, one ring is held fixed and the other is rotated through every position. When the sizes differ, the smaller ring is aligned to ordered sub-cycles of the larger one, which allows gaps. Each arrangement is scored by the summed descriptor distance, and scores are normalised by the number of neighbours used, so large well-matching collections are not penalised against small poorly matching ones.

### Resection by standard formulae

The solve uses the collinearity equations, as in established monoplotting tools, with an iterative Levenberg-Marquardt adjustment. An attempt to run the adjustment on the GPU gave output that disagreed with the reference monoplotting software, so the resection runs on the CPU, where the results agreed. This became the bottleneck, taking up to several minutes in some tests because of the number of keypoints.

### A test matrix that isolates one change at a time

Each case varies five attributes: baseline or proposed matching, region size (20, 50 or 100 m square around the camera), raw matches or RANSAC-filtered matches, all keypoints or only those in the lower half of the ground image, and free or height-pinned resection. The lower-half option avoids keypoints above the horizon line. Pinning the height lets planar error be read independently of the full 3D solution.

<div class="callout callout-note"><strong>Why the ground truth for matching is separate from the resection</strong><p>Match and inlier counts are judged against manually verified homographies between the image pairs, and filtered to the region in front of the camera, because points above the horizon map to coordinates behind it. The resection itself is run with no priors on the camera.</p></div>

## Results

Matching, from the chapter's keypoint table:

- Average inlier improvement of about 42 times across the datasets; the 20, 50 and 100 m region sizes gave 51.8x, 53.6x and 42.0x overall.
- Mapillary, 20 m region: baseline 440 matches and 9.7 inliers; proposed 6,786 matches and 315.8 inliers.
- Wetlands, 20 m region: baseline 93.0 inliers; proposed 3,408.2 inliers.
- Campus, 100 m region: baseline 0.7 inliers; proposed 5.5 inliers.

Resection, overall median translation error across datasets:

| Region size | Baseline | Proposed |
| --- | --- | --- |
| 20 m | 16.7 m | 9.5 m |
| 50 m | 30.5 m | 18.4 m |
| 100 m | 67.3 m | 17.5 m |

Overall median rotation error was between 2.5 and 3.1 degrees for both approaches. The chapter reports that the best proposed solutions reach sub-metre translation error, and that baseline matching could reach it only rarely.

In the single sample reviewed qualitatively for each dataset, the baseline resolved 24 of 48 test configurations on Mapillary, Campus and Wetlands alike. The proposed method resolved 8 on the Mapillary sample, 7 of them within 30 m of ground truth, and none on the Campus sample.

## Limitations and what could change

Repetitive features are the main failure. Campus has them in abundance, both natural and built, and the proposed method gained least there. In the wetlands data, vegetation texture meant that region size mattered more than the choice of method. More matches also means more false matches, and the method does not remove them by brute force.

Rotation is the weak part of the pose. Mean rotation error stayed low, which seems at odds with the variable translation results. The per-axis distributions show errors close to 90 degrees on some axes and very tight medians near zero on others. The hypothesis, stated as such in the chapter, is gimbal lock during the solve when mismatches are present, plus the loss of failed Campus cases from the statistics. It could be tested by solving with a different rotation parameterisation.

<div class="callout callout-warning"><strong>Scope of the evidence</strong><p>Each dataset has 25 test images, and the qualitative reading above rests on one sample per dataset. The Campus failures also remove cases from the aggregate figures. The averages are heavily skewed by outliers, so medians, interquartile ranges and RMSE are used rather than means.</p></div>

What could change, and what the chapter proposes as future work:

- Extend the neighbourhood to neighbours of neighbours, to a chosen depth.
- Use a neural network to obtain a rough pose prior, then refine it with standard monoplotting.
- Extend the colour scheme, for example combining illumination and hue into a form of colour triangulation, to widen the search for correct matches while improving illumination invariance.
- Address repetitive features directly, in a way that can use GPU acceleration.
