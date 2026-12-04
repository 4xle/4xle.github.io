---
layout: project
media: cvgl-camera-resection-evaluation
title: "Camera resection as cross-view geo-localisation"
track: "Photogrammetry and vision"
summary: "Locating a ground photo on an aerial map with no pose prior, by improving keypoint matching under extreme viewpoint change and then solving a camera resection."
tags: [photogrammetry, computer-vision, geo-localisation, monoplotting, gpu, python]
role: "Dissertation Chapter 3"
period: "Published paper, 2025"
order: 2
paper_url: https://doi.org/10.1016/j.ophoto.2025.100090
paper_venue: "ISPRS Open Journal of Photogrammetry and Remote Sensing, 2025"
---

## The problem

Cross-view geo-localisation asks where a terrestrial photograph was taken, given an aerial image of the area. The two views are very different. The aerial image looks straight down and the ground photo looks roughly sideways, so the transition tilt between them is 70 to 90 degrees. Classical keypoint matching copes badly with that. Deep networks cope better, but they need training data and need retraining when a place changes. Structure from motion and SLAM can recover camera pose, but only from a dense collection of views.

{% include video.html name="overview" caption="From a ground photo and an aerial map to a camera position: better matches, then a resection. Silent animation; figures are from the dissertation chapter." %}

Monoplotting, also called single camera resection, needs far less. It takes one terrestrial image, one nadir image and a digital surface model, and solves for the camera pose from 2D to 3D point correspondences. Its weakness is the correspondences: if they are poor, the solve is poor. The question was whether a fully automatic version, with no initial pose, could work.

## What was built

A matching procedure that feeds a standard monoplotting solve with many more correct correspondences, plus an evaluation of that pipeline in three environments.

- Affine keypoints for both images, which simulate different camera views by warping the image and unwarping the detected points.
- A colour label for every keypoint, taken from a hand-defined quantisation of HSV colour space, used to restrict which keypoints may match.
- A triangulation over each image's keypoints. Every keypoint is treated as a small group made of itself and its direct neighbours, and groups are compared by how well their neighbours line up.
- A resection stage that solves the collinearity equations iteratively from the matches.

The evaluation used an urban dataset (Mapillary Metropolis, Detroit), a hybrid campus dataset and a synthetic natural wetlands dataset, with 25 test images each.

## How it works

Affine keypointing produces many more keypoints than plain SIFT, which helps at high tilt but multiplies the work in every later stage. The colour labels cut that work down, because a keypoint only needs to be compared with keypoints that share its label.

Matching starts with a deliberately loose ratio test, so that true matches survive the viewpoint change at the cost of many false ones. Keypoints that still have several candidates are then ranked by their neighbourhoods. Each candidate pair is scored by trying the ways the two neighbour rings can be aligned, allowing gaps when the rings differ in size, and totalling descriptor distances, normalised by the number of neighbours used. The candidate whose surroundings agree best wins.

The surviving matches give 2D image points and 3D points read from the surface model. These go into a Levenberg-Marquardt resection. Each case was also run with the camera height pinned to its true value, so that horizontal accuracy could be judged apart from the full 3D solution.

## Outcome

The proposed matching found many more correct matches than ratio-test matching on the same affine keypoints: an average inlier improvement of about 42 times across the datasets. In the Mapillary data at the 20 m region size, the average inlier count rose from 9.7 to 315.8. Median overall translation error fell in every region size tested, for example from 67.3 m to 17.5 m at the 100 m region size.

The results were not uniform. Campus, with its repetitive buildings, vegetation and paving, saw a much smaller gain in inliers, and in the single sample examined qualitatively the proposed method produced no solutions at all. The wetlands results improved clearly only at the largest region size. These cases are reported alongside the successes, because they show where the method stops working.

## Skills

- Photogrammetry: camera resection, collinearity equations and georeferenced orthomosaics with surface models
- Feature matching: affine keypointing, RootSIFT, ratio tests and RANSAC
- Computational geometry: Delaunay triangulation and neighbourhood comparison at large scale
- GPU data processing with RAPIDS and Parquet
- Experimental design: controlled comparisons across datasets, region sizes and constraints

## Links

- [Deep dive]({{ '/academic/cvgl-camera-resection-evaluation/deep-dive/' | relative_url }}): design decisions, results and limitations
- [Paper](https://doi.org/10.1016/j.ophoto.2025.100090), ISPRS Open Journal of Photogrammetry and Remote Sensing, 2025
