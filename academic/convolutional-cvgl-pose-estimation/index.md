---
layout: project
media: convolutional-cvgl-pose-estimation
title: "Convolutional cross-view pose estimation with multi-temporal aerial imagery"
track: "Photogrammetry and vision"
summary: "Extending a convolutional cross-view pose network to train on several years of aerial orthoimagery, so heading is learned under looser orientation priors."
tags: [deep-learning, cross-view-geolocalisation, pose-estimation, orthoimagery, pytorch, photogrammetry]
role: "Dissertation chapter 4: supplies a planar position and heading starting estimate for the camera resection work in chapter 3"
period: "PhD dissertation research"
order: 3
paper_status: "in submission"
---

## The problem

The two chapters before this one show that a single terrestrial camera can be placed against an overhead image by matching keypoints alone, with no camera priors. Feature matching stays fragile under extreme viewpoint change, though, and the solution benefits from a good starting value. A network trained on the same data could estimate planar position and heading directly, which is half the adjustment parameters, and hand them to the resection step as initial values.

{% include video.html name="overview" caption="A ground photo and an overhead image give position and heading; several years of aerial imagery let heading be learned under a looser prior." %}

Cross-view geo-localisation (CVGL) research usually reports recall: does the right aerial tile appear in the top few results? Fewer methods localise the camera and estimate its heading, which a resection needs. The convolutional cross-view pose estimation network (CCVPE) does both, but it was trained against one aerial image per area, and it needs a tight bound on the orientation noise during training to get heading right.

## What was built

An extension to CCVPE that treats the overhead imagery as multi-temporal. Instead of one aerial image per area, the network trains on every available orthoimage of that area, from different years and at different ground sample distances, each with its own aerial encoder. The hypothesis was that repeat coverage would push the network towards features that persist between collections, such as road layout and building footprints, and away from transient ones such as parked cars and foliage.

The study also evaluates the original network on two additional datasets:

- **Mapillary Metropolis**, downtown Detroit: terrestrial imagery with aerial orthoimagery, supplemented by coastal survey imagery.
- **Campus**: terrestrial panoramas and aerial orthoimagery from the university's MANTIS Lab, supplemented in the same way.

## How it works

CCVPE encodes the ground image and the aerial image with EfficientNet-B0 backbones. The aerial encoder is multi-scale. Ground descriptors are matched against the aerial features at several scales to produce a localisation heat map, and an orientation decoder produces a heading vector field over the same area.

In the extension, each temporal band of aerial imagery gets its own EfficientNet backbone. The output tensor of each feature layer is averaged across bands, and the rest of the network runs as originally defined.

Training had to change in two other ways:

- Batches are built so that the position noise and orientation noise are drawn once and applied identically to every temporal band. A sample therefore returns one overhead crop per band, all covering the same region at the same orientation.
- The size of a dataset becomes the number of ground images multiplied by the number of aerial datasets. Epochs are extended so baseline and extended models process about the same number of training samples, and metrics are plotted against the baseline's training step.

Four settings of heading-noise constraint on the training data were evaluated: strict, half, quarter and unconstrained. Each was run for the baseline and for the extended network.

## Outcome

On Mapillary, the extended network learned heading under noise ranges where the baseline did not. With a quarter-range constraint (plus or minus 135 degrees), the baseline never learned orientation, while the extended model reached about 24 degrees of mean orientation error at the baseline's final step. With a short further extension of training it reached about 8 degrees, close to the strictly constrained models. Planar error improved slightly.

On the much smaller Campus dataset, planar error improved, with a mean about 10 m better, and the median stayed the same at 5 to 7 m. Heading did not improve: the baseline was better. This is attributed to the small area, repeated parking-lot texture and larger changes between collections.

The finding is conditional: multi-temporal aerial imagery can stand in for hard-to-collect multi-temporal ground imagery, provided the temporal bands are consistent and there is enough data.

## Skills

- Extending a published deep network: backbone changes, feature fusion, batch construction and training schedule
- Preparing geo-referenced training data from vehicle panoramas and multi-year orthoimagery, including alignment of coarser imagery to finer
- Experiment design with matched training budgets and a clear baseline
- Interpreting orientation and position error curves, including failure cases
- Linking learned pose estimates to classical photogrammetry as initial values

## Links

- [Deep dive: design decisions, results and limits]({{ '/academic/convolutional-cvgl-pose-estimation/deep-dive/' | relative_url }})
