---
layout: deep-dive
media: virtualot
title: "VirtuaLot: deep dive"
parent: virtualot
---

{% include video.html name="internals" caption="The pipeline step by step: uncalibrated camera, monoplotting, accuracy, detection and tracking, occlusion from the DSM, and the negative result for automated matching." %}

## Context and constraints

The study area is a parking lot at Texas A&M University-Corpus Christi, about 93 m wide and 118 m long. There are two data sources.

- **Terrestrial video.** An AXIS Q6044-E PTZ camera in a weatherproof dome, recorded at 1280 x 720 and 30 frames per second, about 15 m above the ground plane and looking about 20 degrees below the horizon. The two video samples were recorded in December 2016 and September 2017.
- **UAS imagery.** An eBee fixed-wing platform with a 20 MP SenseFly SODA camera flew at about 91 m over the campus, collecting 1,565 images at an average ground sample distance of 2.78 cm. Pix4D Mapper produced the orthomosaic and DSM. Nine ground control points tied the survey down, with a vertical RMSE of 0.9 cm over the survey area.

The constraints that shaped everything else:

- The camera cannot be calibrated usefully. Its dome and mechanisms change with air temperature, pressure and humidity, so a checkerboard calibration taken in the morning differs from one taken at midday.
- Monoplotting normally needs a known, static camera pose, and the work deliberately did not supply it. The surveyed camera position was kept for validation only.
- The DSM has to be good on the ground plane. The expected vertical deviation of the lot surface is 2 to 4 cm or less.

## Design decisions

### Work with the uncalibrated camera

Instead of calibrating, the work analysed the raw video and measured the error that the uncalibrated view introduced into the final result. The distortion shows up as large deviations in two corners of the registered image, which are attributed to the lens and the dome together.

<div class="callout callout-story"><strong>Why calibration was abandoned</strong><p>Attempts to compute valid calibrations over the course of the study kept giving different answers. The housing expands and contracts over a Texas day, and the return-to-home position and zoom of the camera drift with it. A calibration that is right in the morning is wrong by afternoon. Treating the error as something to measure, not remove, gave a result that does not depend on the camera behaving.</p></div>

### Detect only where vehicles appear, then track

The pipeline uses Darknet for detection and OpenCV trackers for the frames in between. Detection runs on small regions where vehicles enter and leave, because the network is more accurate and faster on small inputs. Options in the pipeline include the network used, the tracker, how input tensors are arranged, the size of the tracked patch, and a motion trigger from CPU or GPU background subtraction that cuts calls to the network. All combinations of these options were swept and compared with a ground truth.

The ground truth came from a separate, semi-automated annotation routine: background subtraction, contour bounds, and a linear regression that checks whether an object's size is plausible for its position, followed by a centroid tracker and manual review. It was accurate, but hard to set up and not robust to camera movement.

### A smaller network trained on a subset of PASCAL VOC

A custom Darknet model was trained on the bus, car and motorbike classes from PASCAL VOC 2007 and 2012, using the same 16,551 training and 4,952 testing images as the published model, for 45 epochs instead of 135. The result was very close to the full model in behaviour, only slightly faster, and the chapter notes that it sits near the limit of being over-fit.

### Monoplotting as the registration step

The camera pose was solved from manually matched points with the linear collinearity equations. Elevation for each point comes from the DSM. The solution used 399 manually annotated point pairs, split into seven recursively growing groups, to see how the number of points changes the result. The points were filtered to ground-level features and to those with temporal overlap between the two views.

### Occlusion from the DSM

Once the registration exists, the DSM is projected into the camera view, the ground plane is removed by threshold, the image is masked to the region of interest, and a Hough transform is run. The widest aligned pair of near-vertical lines gives the width of an occluding region, and the highest horizontal line comes from the DSM height by trigonometry. The tracker then knows when a vehicle may be hidden.

### Automating monoplotting with keypoints

SIFT, SURF, ORB, AKAZE and BRISK, and an affine version of each, were tested on every frame of the low-traffic sample. Each ran on the full frame and on a version masked to the parking lot. The masked runs shared the ground-plane mask from the occlusion step.

## Results

All numbers are from the chapter.

- **Registration accuracy.** The camera view covered 9,360.08 m² of about 10,900 m². Of that, 6,603.82 m² (70.5 percent) transformed within 1.5 m, and 2,722.69 m² (29.08 percent) between 1.5 m and 4.9 m, so 9,326.51 m² (99.6 percent) transformed within 4.9 m. Only 33.56 m² did not.
- **Camera position.** The solution from manual points was 1.14 m from the total-station position.
- **Tracking.** In the low-traffic sample (6,646 frames, 46 vehicles) the centroid method averaged 49.67 detections against the ground truth's 46.1, at about 29 frames per second. In the high-traffic sample (4,616 frames, about 200 vehicles) tracking stability values were close to zero for every tracker (0.01 to 0.12 on a 0 to 1 scale), and the ground truth itself scored 0.04.
- **Occlusion.** 9 of 12 occluding features were detected reliably.
- **Automated registration.** Of 119,628 pose estimates, 12,160 (10.2 percent) fell outside the data collection area, 70,822 (59.2 percent) fell inside it but outside the study area, and 36,646 (30.6 percent) fell in the study area. One estimate was within 1 m of the surveyed position, two more within 2 m, and about a dozen within 5 m.
- **Before and after occlusion handling.** Before the occlusion detection, tracking a vehicle until it left the view was almost zero percent in both samples.

<div class="callout callout-note"><strong>Reading the 70.5 percent</strong><p>The two thresholds come from vehicle dimensions: 1.5 m for the width of a small vehicle and 4.9 m as the upper limit for its length. A pixel that is accurate to the width limit is good in any orientation. A pixel accurate only to the length limit is good when the vehicle is seen along its long axis, which is how most vehicles appear in this view.</p></div>

## Limitations and what could change

<div class="callout callout-warning"><strong>Automated monoplotting did not work</strong><p>The chapter reports this as a negative result. Mismatched keypoints, repeated features and large featureless areas pulled the iterative adjustment towards a degenerate solution. The single sub-meter result came from one frame of a masked ABRISK run and was an outlier for that method.</p></div>

The chapter offers a three-part explanation, which is treated as a theory and not a proven cause.

- A small fraction of mismatches, roughly one keypoint per thousand outside the study bounds, were spread among correct matches and could sit far from the edges.
- The adjustment drops points to reduce error, and with so many weak correct matches it was more likely to drop those than the mismatches, so mismatches gained weight.
- Wrong keypoint matches pick up wrong elevation values from the DSM, which skews the solution further.

Other limits:

- **Lens distortion.** The corners of the registered image show the largest errors, and distance from the camera adds error as detection centroids are projected to the ground.
- **High traffic.** The pipeline suits low-traffic areas or smaller scopes. A busy lot needs more robust detection and trackers that resist similar-looking features. Trackers that keep their lock in the egress regions can also hide new vehicles nearby.
- **Over-fit detector.** The subset-trained network had limited training data and a narrow spatial spread of the target classes.
- **Occlusion detection** depends on DSM quality. Trees with missing or underestimated elevations were missed.
- **More points are not always better.** Larger sets of point pairs tightened the solution in sub-metre steps but increased misalignment near the image edges.

What could change: constraining the keypoint matching itself, for example by reducing mismatches before the adjustment, since the chapter's explanation points at the matches and the adjustment order as the cause. Another change is moving to detectors and trackers designed for dense traffic.
