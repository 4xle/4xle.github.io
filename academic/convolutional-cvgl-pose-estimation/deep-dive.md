---
layout: deep-dive
media: convolutional-cvgl-pose-estimation
title: "Convolutional cross-view pose estimation with multi-temporal aerial imagery: deep dive"
parent: convolutional-cvgl-pose-estimation
---

{% include video.html name="internals" caption="The network, the per-year encoders and their average, shared training noise, the results on Mapillary and Campus, and the limits." %}

## Context and constraints

The task is to take a ground-level image and an overhead nadir image that covers its neighbourhood, and recover the planar position (x, y) and heading (kappa) of the ground camera. Tools that solve that from a ground image, aerial image and camera model exist, but they depend on feature matching under extreme viewpoint change. This chapter builds a network that supplies position and heading as initial values for the monoplotting solution in the previous chapter.

The constraints that shaped the study:

- The training data is the same data that would be used for monoplotting: geo-referenced terrestrial imagery with pose, and aerial orthoimagery of the same area.
- Historical aerial imagery is easy to obtain. Multi-temporal, geo-referenced and pose-tracked terrestrial imagery is not.
- The baseline, CCVPE, treats every sample in isolation and only beats the earlier SliceMatch model on heading when the training noise on heading is tightly bounded. Without a plus or minus 10 degree constraint, its localisation is a moderate gain and its heading is worse, with occasional full inversions.
- The datasets that could be built are small and uneven. Mapillary is large and spread over an urban area. Campus is tiny.

## Design decisions

### Make the overhead imagery the multi-temporal side

The original study gets temporal variety from the terrestrial side, using Oxford RobotCar traversals under different weather and lighting. This is reversed here: one terrestrial image per place, several aerial images per place. The motivation is availability, since years of orthoimagery already exist for most areas, and it also gives the network a direct training signal about what stays the same. If a feature appears in every year, it is a better anchor than one that is only in one.

### One encoder per temporal band, averaged per layer

Each temporal band has its own EfficientNet backbone. Feature tensors at each layer are averaged across bands before the volume sampling and feature projection steps. Averaging keeps the downstream network unchanged, so the comparison with the baseline isolates the change at the aerial encoder. The cost is that averaging cannot weight a band as more reliable than another.

### Separate position and orientation noise in batch creation

Training perturbs the ground-truth position and heading so the network does not over-fit. With several overhead images per sample, the same perturbation has to apply to all of them, or the bands would show different regions at different rotations and the average would be meaningless. Batch creation was changed so that position and orientation noise are generated separately and then applied identically to each band's crop.

### Equalise training budget, then align the plots

The extended model sees every combination of ground and aerial sample, so a dataset is as large as the ground count times the number of aerial bands. The epochs for Mapillary and Campus were extended to give both models about the same number of sample presentations. Where metrics are compared, the extended model counts one training step per band for each sample, and its curves are aligned to the baseline's step axis. Otherwise the extended model would appear to learn faster simply because it processes more samples per step.

### Test on heading constraints, not just on the default

Four heading-noise settings were run: plus or minus 10 degrees (strict), 90 degrees (half), 135 degrees (quarter), and unconstrained. Planar noise stayed in a 40 by 40 m patch around the aerial centre, as in the original study, so heading is the main variable. Validation and test use only aerial-terrestrial pairs from the datasets themselves and exclude the supplemental coastal imagery, so the evaluation is on the same imagery in both arms.

### Datasets built for the study

Mapillary Metropolis is downtown Detroit, with 20,548 samples over about 4 km² and a path length of 50 km. Only the left- and right-facing cameras are used, because the front and rear views contain parts of the recording platform; that halves the sample count. Panoramas are split into four 90 degree views. Aerial imagery comes from 2017 and 2022 at 7.5 cm per pixel (Table 4.12 lists 7.5 cm and 60 cm for the two sources), with the 60 cm coastal imagery as the supplemental band.

Campus has 1,179 samples over about 0.1 km² and a 2 km path, from a Ladybug 5 panoramic camera. One of five cameras is used, because it is the only one guaranteed to be free of the platform, which cuts the sample count by a factor of five. Views are 72 degrees. Aerial imagery is 4.2 cm per pixel, with 60 cm imagery as the supplemental band, from 2022 and 2023. Ground-truth pose is synchronised with an inertial exploration suite after processing.

For both, the coarser orthoimagery is aligned to the finer with a conformal transformation, with an RMSE generally within one pixel of the coarser dataset. Splits are 60%, 20% and 20%, as in the original paper.

<div class="callout callout-note"><strong>Validating the baseline first</strong><p>Before anything was added, the original CCVPE was trained from scratch on its own datasets, KITTI, VIGOR and Oxford RobotCar, to check that it trained consistently on the available hardware and that the new datasets were being compared to a valid benchmark.</p></div>

## Results

All numbers below are from the chapter.

**Mapillary**

- Median planar error is about half the mean, or slightly better than half, for every heading constraint, in both baseline and extended models.
- Planar error improves slightly for the extended model at the same training step.
- Unconstrained heading: neither model resolves orientation.
- Quarter constraint (plus or minus 135 degrees, a 270 degree range): the baseline does not learn heading. The extended model reaches about 24 degrees of heading error by the baseline's final step. Continued for a short time, it approaches about 8 degrees, which is comparable to the half-constrained extended model and near the strictly constrained one.
- Strict constraint: both reach very low errors, with the extended model slightly better and about 1.5 degrees of heading error.
- The conclusion reports median heading error within 10 degrees with a noise range 13.5 times wider than the strictest setting tested.

**Campus**

- Planar distance errors start almost three times higher than Mapillary and settle about a quarter of the way through training.
- The extended model's mean planar error is lower, about 10 m better. Median planar error is the same for both, between 5 and 7 m, and about half the mean.
- Heading: the baseline outperforms the extended model on average and median error. Both fail to learn heading when it is unconstrained. With half and quarter constraints, the baseline improves sharply about halfway through training while the extended model plateaus. Under strict constraint both behave similarly.

<div class="callout callout-story"><strong>Same method, opposite heading result</strong><p>On Mapillary the extra aerial years made heading learnable under a much looser prior. On Campus the same change left the baseline ahead. The qualitative panels show why a single number hides this: the Mapillary extended model's high-confidence localisation areas are more tightly clustered, and at the quarter setting it produces at least part of a coherent heading field where the baseline does not. On Campus the baseline's quarter-constrained field is less developed than its half and strict runs, yet its quantitative heading error ends up ahead of the extended model's.</p></div>

## Limitations and what could change

Why Campus did not follow Mapillary is not established by the experiments. The chapter offers three factors that could compound:

- **Temporal variation.** Parts of the Campus aerial imagery differ visibly between years because of foliage and parking occupancy, even though the gap to the terrestrial capture is shorter than in Mapillary.
- **Size and repetition.** Campus covers about 0.1 km² against about 4 km² for Mapillary, and parking lots repeat across it, with uniform texture on landmark buildings.
- **Data volume and field of view.** Mapillary has about 16 times as many samples and a 90 degree view, against 72 degrees on Campus.

The ablations that would separate these were not run, such as subsampling Mapillary to Campus size. That would be the first addition.

Further possible changes:

- Treat the multi-temporal imagery as a volume and extract features from it directly, instead of averaging per-band features. Averaging cannot discount a band whose content has changed.
- Add a joint attention-mapping module that weights transient features below permanent ones, and allows direct masking during training. That would help when data is scarce, or when segmentation is available from an object detection step.
- Quantify temporal consistency of the bands before training, since the results suggest that care with consistency matters most on small, repetitive areas.
- Test with the resection step attached, to measure how much the partial initial values shorten the solution.

The chapter's conclusion is that under the strictest training conditions the extended model gives reasonable partial initialisation for the six degree-of-freedom resection, and that robustness to heading noise lets training use datasets with low-accuracy ground truth.
