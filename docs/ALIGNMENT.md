# Visible rail breaks and sideways shifts

Open **Inspection desk**, select an archive photo or upload a field photo, and choose **Scan photo**. The orange outline marks the most suspicious region for a visible break or sideways shift. Numbered yellow boxes come from the existing component detector. Surface wear has its own 0–7 estimate. A gap can interrupt the running surface enough for that separate grade to be unavailable.

The program stores the alignment result with a new photo check, including scans opened from a visit. Reopening an earlier photo check runs the alignment detector on its saved image and adds the result. A photo can have an alignment finding and no numbered component boxes.

## What was trained

A small neural network learned from real photographs with hand-marked regions showing visible separation, abrupt displacement or a bend in the rails. Comparison images include visually continuous rails, ordinary joints, damaged components and curves. The marks are project annotations based on appearance. They are not engineering measurements or expert-confirmed track alignment labels. One output class covers these related appearances.

The local model reuses frozen visual features from three stages of the packaged RailEval ResNet18. Its new 64-unit classifier scores locations on a 20 × 20 grid. Training uses rotated, shifted and flipped copies of training photos and difficult background regions from that same partition. At inference time the program combines the full view with overlapping crops. When a score crosses the validation threshold it outlines an area around the strongest response. This box is a review region. Its width does not measure displacement.

## Evaluation

The training set contained 39 marked images and 108 comparison images. The validation set contained 7 marked images and 15 comparisons. Augmentations belong only to training. The threshold was set from validation scores before the reported test run.

| Test result | Images |
| --- | ---: |
| Marked examples | 9 |
| Marked examples flagged | 6 |
| Flags with their centre inside the reviewer's marked region | 5 |
| Comparison images | 24 |
| Comparison images flagged | 4 |

The test photos are a small, selected collection. The counts cannot establish accuracy across railway networks or all viewing conditions. A weak or missing response can occur on genuinely damaged track. Switches, joints, shadows, long-distance views and partial obstructions can also mislead the detector. A single photograph does not establish the surveyed track centreline, a displacement in millimetres or suitability for train operation.

## Reproducing the model

The image names, partitions, SHA-256 hashes, marked coordinates and individual Commons source URLs are in `docs/alignment_annotations.csv`. The RTFD source is the original V2 ZIP linked by the dataset maintainers. The external training images are not needed to run the app.

1. Download **RailwayDefectDetectionDatabase V2.zip** from the RTFD repository. [RTFD dataset](https://github.com/fangvv/RTFD-Dataset)
2. In the VS Code terminal, use the project’s Python environment. With the downloaded ZIP in the project root, run the command below. The optional download flag fetches the named Commons originals or previews and verifies their hashes. The training command writes its result to a separate output folder.
3. The input feature extractor is the packaged `models/surface_cls.onnx`. Its original surface-classification output and the three feature-map outputs are present in this release. [RailEval](https://github.com/cvlab-stonybrook/RailEval)

```powershell
.\.venv\Scripts\python.exe scripts\train_alignment.py "RailwayDefectDetectionDatabase V2.zip" --commons data\alignment_sources --download-commons --output outputs\alignment_training
```
