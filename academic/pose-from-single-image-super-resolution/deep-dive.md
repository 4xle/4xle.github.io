---
layout: deep-dive
media: pose-from-single-image-super-resolution
title: "Camera pose from single-image super-resolution networks: deep dive"
parent: pose-from-single-image-super-resolution
---

{% include video.html name="internals" caption="The midpoint argument, the training setup, how pose is measured, the results from Table 1 and why the networks overfit. The animation is schematic: images, keypoints and offsets are illustrative, and only the bars are drawn from the paper." %}

## Context and constraints

Two families of camera-pose methods sit either side of a gap. Neural networks such as PoseNet are fast after training, but their accuracy has a floor: the paper quotes about two metres and a degree for PoseNet, and no clear route to improving on that short of orders of magnitude more or better data. Algorithmic methods built on SfM are more accurate, but they pay in running time and in data preparation. The work aimed to keep the algorithmic accuracy while borrowing speed from networks, by applying a network to one subtask ahead of SfM.

<div class="callout callout-note"><strong>Terminology</strong><p>The paper says "binary camera" for what is called a binocular, two-lens camera here. This page uses "binocular".</p></div>

## Design decisions

### The midpoint argument

Monocular SfM uses the temporal ordering of an image sequence to derive relative camera positions, so its quality is tied to the frame rate and to the IMU it is paired with. A binocular camera adds one known point per frame: the midpoint between the two camera origins. An IMU records the acceleration of one specific offset point, which is also a midpoint of sorts, so the two can be compared directly. The midpoint of the estimated relative pose should coincide with the midpoint computed between the cameras, assuming it stays fixed.

That gives a way to recover pose visually when the platform is perturbed and the IMU readings are affected, and it reduces how far errors compound over time. A monocular camera cannot do this without the second image, hence the interest in synthesising it.

### Why super-resolution networks

Auto-encoding networks, such as EDSR, learn a kind of domain reduction over their targets, similar to principal component analysis, so that they can rebuild a target from a lower-quality input. GANs, such as Pix2Pix, learn feature maps between input and target, scored by a discriminator on how believable the result looks. For pose work the worry is information fuzzing: a believable image is not necessarily a geometrically faithful one. That is why the auto-encoders were expected to do better. The atypical part is the data, not the architecture. The input is a downscaled source image, and the output is a native-resolution image of the scene from the fixed offset position.

### The data-synthesis failure

The first plan avoided finding stereo data at all. The Kings College dataset was processed with VisualSFM to get a point cloud, textured in MeshLab, and rendered into binocular pairs, so as to have data shaped like DTU's training pairs. Super-resolving with textures extracted from a point-cloud model did not work.

The paper's explanation is that the rendered images were too homogeneous, and the sampling noise introduced by a physics-based rendering system overfitted the network, making it unsuitable for general use. That is especially bad when the network is centred on image texture. In theory a few hundred images should be enough for training. In practice the training data either needs to be high resolution or rendered so that sampling noise is negligible. The first route was taken, moving to UASOL and keeping the Kings College subset for isolated testing.

## Evaluation pipeline

Every ground-truth track and every test track goes through the same steps:

1. Build a point cloud with VisualSFM.
2. Load it into Blender with the SBVC Photogrammetry plugin, which extracts the computed camera poses and allows them to be visualised.

How the tracks differ by dataset:

- **DTU:** the ground truth uses all images for a scene subset with shared lighting. The test track runs each model over every other image to generate the missing ones, then interleaves the generated images with the source images. The interleaved sequence is processed the same way as the ground truth, so the deviation of the tested pose track can be seen against it.
- **UASOL:** each camera is processed independently in VisualSFM to give ground-truth tracks. The test sequence is generated from each model using the left-hand images as input, and the output stands for the right-hand sequence, so deviations can be measured.

The keypoint-matching step then compares images: if enough keypoints are detected between two images to solve relative pose, the pair counts as usable, and the direction and length of the shift can be read from where the matches point.

## Results in detail

### DTU

The DTU-trained outputs began promisingly, but the quality was well short of what the networks achieve elsewhere. Peak signal-to-noise ratio was 26 dB at best, and significantly lower at worst, against the published EDSR figure of 34 dB. The paper calls the two not remotely comparable, and the lack of clarity is visible in the output images.

The network seemed moderately successful at moving the subject toward the pose of a frame several steps later in the sequence, and kept recognisable features despite the low PSNR. Neither the SISR variants nor Pix2Pix reached a minimum of the optimisation, or improved clarity much beyond their first epochs.

The keypoint match patterns tell the same story in more detail. Between the network output and the source image, the matches show a somewhat successful leftward shift, with enough keypoints to solve relative pose. Between the output and the expected target, roughly the same relationship holds, which means the network has not managed the full perspective shift: some points trend left, while others are vertically aligned or trend right. The model also gave unexpectedly noisy results on other data, which suggests overfitting.

### UASOL and Kings College

Table 1 gives the figures. UASOL Control Tower rows are binocular. The Kings College rows are monocular, with the model producing the second view from a single image.

| Dataset | Model | Matches | Average distance |
|---|---|---|---|
| UASOL Control Tower (binocular) | Raw data | 100% | about 160 mm |
| | EDSR | 65% | 15 mm |
| | GAN | 100% | 39 mm |
| | RCAN | 100% | 50 mm |
| | Pix2Pix | 100% | 48 mm |
| Kings College (monocular) | EDSR | 72% | 7 mm |
| | GAN | 100% | 2 mm |
| | RCAN | 81% | 11 mm |
| | Pix2Pix | 46% | 0 mm |

Distance is measured as the length of the network-generated position relative to the source image used to generate it. By that definition 0 mm means the generated view sat at the source position, so no shift at all. The Raw data row, at about 160 mm, is read as the real offset the generated views are meant to approach, but the paper does not label it so.

The paper calls these results complex. Most models were good at producing images close enough to the source to be recognised. The gap between validation and testing, however, shows overfitting, likely because a single large scene was the training sample. The offset varies sharply between validation and testing, and the small spread of positions on the test data is likely down to failures to translate and to compute relative pose from the generated images, rather than to accurate positioning.

## Limitations and what could change

- **Overfitting to one scene.** Training on a single large scene is the paper's stated likely cause. More training variety is the main fix.
- **Offset distance.** A shorter offset between the source and the target view should make the shift easier to learn. The paper says reducing it can bring a considerable improvement.
- **Lighting.** Incorporating varied lighting conditions is listed alongside the other two.
- **Which family.** GANs looked far more stable, even on less robust data, so they may be the better choice. This reversed the auto-encoder hypothesis the work started with. It is still not settled: the study is small, and the table has one test dataset.
- **Image quality.** DTU's 26 dB against 34 dB published is a reminder that the networks were not trained anywhere near convergence on this task. The paper does not claim otherwise.
- **What the paper does not show.** It does not close the loop. Synthetic views were not fed into SfM to inflate the data, and a pose estimate was not improved with them. It shows that SISR networks may be able to learn alternate camera poses without extra data dimensions, and it identifies what stands in the way.
