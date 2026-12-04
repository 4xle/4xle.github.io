---
layout: project
media: pose-from-single-image-super-resolution
title: "Camera pose from single-image super-resolution networks"
track: "Photogrammetry and vision"
summary: "Can a network synthesise the missing half of a binocular pair from one image, so camera pose survives loss of the IMU? An exploratory 2020 study, with mixed results."
tags: [super-resolution, gan, camera-pose, structure-from-motion, deep-learning, photogrammetry]
role: "Lead author"
period: "Conference paper, IGARSS 2020 (earlier work, not a dissertation chapter)"
order: 6
glance:
  - label: "Question"
    value: "Can a monocular camera get a synthetic second view?"
  - label: "Data"
    value: "DTU, UASOL, Kings College (test)"
  - label: "Models"
    value: "EDSR, RCAN, Pix2Pix, GAN"
  - label: "Outcome"
    value: "Exploratory; overfit"
paper_url: https://doi.org/10.1109/IGARSS39084.2020.9323098
paper_venue: "IGARSS 2020"
---

## The problem

A camera on a moving platform usually leans on an inertial measurement unit, an IMU, to carry its pose from one frame to the next. When the IMU is disturbed or lost, pose errors compound. A binocular camera has an advantage here: the midpoint between its two lenses is a known point in every frame, which is the same job the IMU does. Most platforms carry only one lens. The question in this paper is whether a network can make up the other half of the pair.

{% include video.html name="overview" caption="A monocular camera loses its IMU, a network is asked to synthesise the second view, and the first results are only partly successful. Silent animation; the layouts are schematic and the bars use Table 1 of the paper." %}

## The idea

Single-image super-resolution (SISR) networks normally take a downscaled image and return a native-resolution version of the same picture. The networks were fed atypical data. The input is the downscaled source image. The target is a native-resolution image of the same scene taken from a fixed offset position, such as the right-hand frame of a stereo pair. If a network can learn that shift, one image gives two views, and two things follow:

- Synthetic views could be used to inflate the data going into structure from motion (SfM), if the generated pose stays reliably offset from the source.
- A real image at a physical location could later be compared against the synthetic one as a measure of pose accuracy.

The starting hypothesis was that auto-encoder networks would suit this better than generative adversarial networks (GANs), because they risk less fuzzing of information.

## Data and models

- **DTU:** objects on a robotic turntable, imaged from a fixed camera under several lighting configurations. Used for training and validation.
- **UASOL:** a head-mounted ZED stereo camera walked through a university campus. Used for training and validation, with the Control Tower subset as the training scene.
- **Kings College:** a subset of the Cambridge Landmarks dataset, used to test the whole process.

The networks were EDSR and RCAN as super-resolution models, and Pix2Pix as a conditional GAN. Table 1 of the paper also has a separate row labelled GAN.

## Results

Table 1 of the paper reports, for each model, a match percentage and an average distance. Distance is the length of the generated position relative to the source image it came from. These are the figures as the paper gives them.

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

The UASOL rows are read as the validation side and the Kings College rows as the test side. The pattern across them is the finding. On the training scene the generated views move well away from the source, though not by the full raw offset. On the test data the offsets collapse to a few millimetres or none, which fits the paper's reading that the networks mostly failed to perform the shift on unseen data.

## Outcome

The paper presents this as initial work, and it is best described as exploratory, with a mostly negative result. The networks learned to produce images close enough to the source to be recognised, and the DTU outputs showed a partial leftward shift. They did not reliably reproduce the perspective change, and they did not generalise. Overfitting was the main failure, probably made worse by training on a single large scene.

Takeaways:

- The variety of the training data is critical to preventing overfitting, and offset distance has a dramatic effect on stability.
- Reducing the offset distance, improving training variety and adding varied lighting should help, according to the paper's conclusion. That was not tested here.
- GANs may be the more suitable family: they looked far more stable, even when trained on a less robust dataset. That reverses the starting hypothesis about auto-encoders.

## Skills

- Framing a pose-recovery problem around a missing sensor, and testing it with a measurable proxy
- Training and comparing super-resolution and image-to-image GAN models on stereo and turntable data
- Building a pose evaluation pipeline from VisualSFM point clouds, Blender and relative-pose estimation
- Diagnosing overfitting from the gap between validation and test behaviour

## Links

- [Deep dive]({{ '/academic/pose-from-single-image-super-resolution/deep-dive/' | relative_url }}): the midpoint argument, the data failure, the evaluation pipeline and what could change
