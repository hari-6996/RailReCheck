# RailReCheck photo detector upgrade

The photo scan now uses the original YOLOv8n network followed by a trained second stage. It checks the image and a horizontally mirrored copy. A gradient-boosted classifier scores proposed boxes using the detector outputs, agreement between the views, box geometry, and local colour and edge patterns. Four gradient-boosted regressors adjust the box edges. The original surface-grade and alignment models still provide their own assessments.

## Before and after on the supplied test split

Both pipelines saw the same 300 photos with 1,494 labeled areas. Each archive marking can match one displayed box of the same group at an intersection-over-union of at least 0.50. The new Precision, Recall and F1 values were also reproduced by the installed app detector.

| Measure | Original | Updated |
|---|---:|---:|
| Matched markings | 474 | 619 |
| Displayed boxes | 1443 | 1785 |
| Precision | 32.8% | 34.7% |
| Recall | 31.7% | 41.4% |
| F1 | 32.3% | 37.8% |
| mAP50 | 38.6% | 43.8% |
| mAP50–95 | 17.2% | 18.7% |


The upgraded scans found 145 more source markings and produced 197 more unmatched highlights (969 to 1,166). There were still 875 missed markings. mAP uses the same offline evaluator for both deployed pipelines, up to 100 boxes per image, a final score floor of 0.001 and 101-point interpolation. Previously published Ultralytics benchmarks, including the 47.8% recall from an earlier run, used different inference or operating settings.

## Which groups changed?

The archive uses numbered group labels. A dash means the test set contained no markings for that group.

| Group ID | Test markings | Previous matches | Updated matches | Previous recall | Updated recall |
|---:|---:|---:|---:|---:|---:|
| 0 | 0 | 0 | 0 | — | — |
| 1 | 298 | 101 | 170 | 33.9% | 57.0% |
| 2 | 234 | 25 | 56 | 10.7% | 23.9% |
| 3 | 157 | 43 | 45 | 27.4% | 28.7% |
| 4 | 11 | 10 | 9 | 90.9% | 81.8% |
| 5 | 8 | 8 | 8 | 100.0% | 100.0% |
| 6 | 268 | 121 | 126 | 45.1% | 47.0% |
| 7 | 193 | 58 | 71 | 30.1% | 36.8% |
| 8 | 141 | 46 | 69 | 32.6% | 48.9% |
| 9 | 184 | 62 | 65 | 33.7% | 35.3% |

See the side-by-side examples in **Project data → Annotated track photos**. One photo shows a recovered group 2 annotation and another shows a loss. The table above includes every test photo.

## Training and evaluation

- Backbone: the existing ONNX checkpoint trained on 6,681 photos. The upgrade freezes those neural-network weights.
- Second-stage fitting: 2,227 training photos, one deterministic copy per original filename stem, excluding stems found in validation or test. Only training annotations supply fitting targets.
- Validation: 606 photos and 2,838 annotations. Validation F1 selected the amount of box adjustment. Each numbered group received a validation-selected display threshold, with shrinkage for sparse groups. Displayed-box F1 improved from 31.3% to 37.2% on validation. Group 0 had no validation or test markings.
- Final test: the fitted second stage and settings were frozen before scoring. The supplied splits hold out images, but related frames cross split boundaries. All 33 test source groups, as derived from the existing filename grouping function, also occur in training and validation. Performance on entirely new recordings is unmeasured.
- Full results, thresholds, per-group scores and model hashes are in `models/photo_refinement_report.json`. The supplied Windows app already includes the dependencies. Python 3.12, scikit-learn 1.8.0, NumPy 2.3.5, joblib 1.5.3 and OpenCV 5.1 were used for this run.

## Reproduce from the project root

Score the exact boxes displayed by the installed app:

```powershell
.\.venv\Scripts\python.exe scripts\score_displayed_boxes.py
```

To train a separate copy and evaluate it, use a new work folder:

```powershell
.\.venv\Scripts\python.exe scripts\train_photo_refiner.py train --work photo-refiner-run --workers 2
.\.venv\Scripts\python.exe scripts\train_photo_refiner.py test --work photo-refiner-run --workers 2
```

Training writes its outputs to the work folder. The display threshold of 0.15 in the older backbone benchmark describes the previous scanner. The upgraded scanner uses the group thresholds stored alongside its trained second stage.
