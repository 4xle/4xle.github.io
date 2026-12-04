---
layout: project
media: virtualot
title: "VirtuaLot: tracking vehicles from a security camera onto a UAS map"
track: "Photogrammetry and vision"
summary: "Registering an uncalibrated security camera to a UAS orthomosaic with monoplotting, then tracking parking-lot vehicles onto the map with deep learning."
tags: [photogrammetry, monoplotting, uas, computer-vision, object-tracking, darknet, opencv]
role: "Lead author"
period: "PhD, 2022"
order: 1
paper_url: https://doi.org/10.3390/rs14215451
paper_venue: "Remote Sensing, 2022"
---

## The problem

A university parking lot was watched by a pan-tilt-zoom security camera. The aim was to turn its video into a map: vehicles moving through the lot, drawn on an aerial orthomosaic, in a form that is not affected by the camera's pan, tilt and zoom.

{% include video.html name="overview" caption="From a security-camera view to vehicle tracks on a UAS map: manual monoplotting, DSM-derived occluders, and the accuracy it reached." %}

Two things made that hard. The camera is not a photogrammetric instrument. Its weatherproof dome and its mechanical home position change with temperature and weather, so no calibration stays valid for long, so the work used the raw, uncalibrated view and measured how much error that introduced. The second problem is occlusion. Trees and light poles hide vehicles, and an algorithmic tracker loses a vehicle when that happens.

## What was built

VirtuaLot, a framework with two parts:

- **A computer vision pipeline** that detects vehicles entering and leaving the lot with a Darknet network, then hands each detection to an OpenCV tracker. KCF, Boosting, TLD, MedianFlow and a centroid tracker were tested.
- **Monoplotting between the two views.** Monoplotting is the single-image sibling of stereo plotting. It takes matched points between a perspective image and an aerial image, reads elevation for those points from a digital surface model (DSM), and solves for the camera pose by iterative adjustment. It is used to register the video to the orthomosaic and then to find occluding objects automatically.

Automating the monoplotting step with keypoint matching was also tried, and the chapter reports why that did not work.

## How it works

Deep learning is used sparingly. Detection runs only in regions where vehicles are expected to enter or leave, and a motion trigger from background subtraction decides when to call the network. That reduces the work done by both the network and the trackers.

For registration, point pairs between a video frame and the orthomosaic were matched by hand, each point's elevation was taken from the DSM, and the camera pose was solved. The solution treats the orthomosaic as fixed and solves for the camera alone.

For occlusion, the DSM is projected into the camera view through that registration. The ground plane is thresholded away, which leaves tall features. Hough lines then find the strongest pair of near-vertical lines in each region, and trigonometry on the DSM height caps the region. The tracker is told when a vehicle is inside such a region, so it can lean on Kalman prediction and extra detection calls instead of losing the vehicle.

## Outcome

- With a manual registration from one video frame, pixels covering 70.5 percent of the registered area transformed to within 1.5 m, the width of a small vehicle. A further 29.08 percent transformed to within 4.9 m, the length of a short vehicle, which gives 99.6 percent where a vehicle is seen along its long axis.
- The solved camera position was 1.14 m from the total-station survey position.
- Automatic occlusion detection found 9 of the 12 trees and light posts that occlude vehicles in the video.
- A Darknet detector with a centroid tracker matched the ground truth annotations one-to-one in the low-traffic sample. The high-traffic sample needed more robust detection and tracking than the pipeline offered.
- Automating monoplotting with keypoints was a negative result. Of 119,628 pose estimates across five keypoint methods and their affine variants, one was within 1 m of the surveyed position.

The paper is useful for what it shows as well as what worked: manual monoplotting is a workable registration even for an uncalibrated camera, and automating it needs more than off-the-shelf keypoint matching.

## Skills

- Photogrammetry: monoplotting, collinearity equations, DSM-assisted pose estimation
- UAS survey data: orthomosaic and DSM products, ground control and total-station ground truth
- Object detection and tracking with Darknet and OpenCV, including parameter-sweep evaluation against a semi-automated ground truth
- Designing evaluations that report failure honestly, including a negative result over 119,628 trials

## Links

- [Deep dive]({{ '/academic/virtualot/deep-dive/' | relative_url }}): design decisions, results and limitations
- [Paper](https://doi.org/10.3390/rs14215451), Remote Sensing, 2022
