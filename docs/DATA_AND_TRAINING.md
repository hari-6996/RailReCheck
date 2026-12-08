# Data and training

## Geometry inspections

The supplied `Data.20150707(1).zip` contains the RAS problem-solving competition training and testing workbooks. RailReCheck reads the **Training dataset** worksheet of the training workbook and retains the 23,847 rows carrying an original RED or YEL label. Record IDs start at one in filtered workbook order. This preserves the identifiers used in the earlier local project. The original defect number is stored separately in `source_defect`. The supplied workbook’s separate testing file is not used as labeled ground truth.

| Geometry type | Red | Yellow | Total |
| --- | ---: | ---: | ---: |
| DIP | 1,003 | 3,358 | 4,361 |
| SURFACE | 1,416 | 6,161 | 7,577 |
| XLEVEL | 4,068 | 7,841 | 11,909 |
| Total | 6,487 | 17,360 | 23,847 |

The inspection dates range from 2007-01-17 to 2013-11-21. The worksheet describes length in feet and amplitude in inches or degrees according to the measurement. Track classes represented in the usable records run from 2 through 5. The site conversion uses 1 mile = 1,609.344 m.

**Historical match** requires an earlier inspection date and the same line, track and defect type within 25 m. The dashboard counts individual red records with at least one such match. Multiple records can describe the same location. **Visit grouping** uses the same line, track and inspection date within 500 m of the selected milepost. These distances are project search settings.

The measurement model accepts four fields: defect type, track class, signed amplitude and defect length. It reproduces the historical priority label. The test partition has separate line/track combinations, using GroupShuffleSplit with seed 42. A random forest with 100 trees and minimum leaf size 2 was fitted on 19,046 records. On 4,801 held-out records it achieved macro-F1 0.9949. The majority baseline achieved 0.4079. Of 1,494 red test records, 1,481 were predicted red. The remaining 13 were predicted yellow. Historical labeling can closely follow measurement thresholds. These results do not establish severity, current conditions or performance on another network.

Source and competition archive: https://connect.informs.org/railway-applications/new-item3/problem-repository16

## Track photographs

Ravikant Mordia and Arvind Kumar Verma, *Multi-class defects in railway tracks*, Mendeley Data, version 2 (2026). CC BY 4.0. Associated study: *Multi-class rail defect detection using advanced artificial intelligence*. The original images and annotations are packaged in the supplied YOLO archive. The application creates thumbnails, indexes matches and produces model overlays. Dataset page: https://doi.org/10.17632/88sh5y3tmj.2 . Associated paper: https://doi.org/10.1016/j.hspr.2026.03.002 . License: https://creativecommons.org/licenses/by/4.0/

The publisher describes 7,585 images. The counts below come from processing the uploaded ZIP and reflect the exact files used for this project. Each image must have a same-stem label file. The builder validates that labels have five YOLO fields, checks class IDs and box dimensions, and removes exact image duplicates across splits by SHA-256, keeping test first. This upload had no exact duplicates among the matched selections. Images paired with an empty label file are kept as background examples.

| Supplied split | Matched photos | Annotation boxes | Matched empty label files |
| --- | ---: | ---: | ---: |
| Train | 6,681 | 31,217 | 25 |
| Validation | 606 | 2,838 | 6 |
| Test | 300 | 1,494 | 3 |
| Total | 7,587 | 35,549 | 34 |

Training filenames contain 2,227 different base frame names after removing Roboflow export suffixes. The 6,681 training files include variants. The splits are image-based; frames from a single video can be closely related. Folder and text files in this upload do not contain a verified numeric ID to defect-name mapping. The inspection desk describes the position of each marked area. The original codes 0 through 9 remain in the photo data and an optional archive filter. Group 0 has 138 training annotations and none in validation or test.

The geometry and photo archives have no shared record or reliable location key. Field evidence is explicitly attached to an individual task. A separately labeled archive reference requires a reviewer, a stated verification source or measurement, and confirmation that the image shows the same damage. Each reference is recorded against one inspection ID. The photos do not supply severity or priority labels. Each archive check compares its stored boxes with the annotations for that exact image using the evaluation rule below. A reviewer can transcribe, correct or withdraw a damage grade from a separate report identifying the same photo. Field photos can have measurements explicitly confirmed at the same spot. The latest of those checks supplies the estimated review priority. Out-of-range readings are shown as uncertain. Archive photos are used independently of measurement examples.

## Rebuild the project assets

Run optional training in a separate environment. Training dependencies can require a large download. For CPU-only installations use the CPU distribution of PyTorch. The initial `yolov8n.pt` pretrained checkpoint can be downloaded automatically by Ultralytics, or provided by local path.

```powershell
python -m venv .training
.\.training\Scripts\python.exe -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
.\.training\Scripts\python.exe -m pip install -r requirements-training.txt
.\.training\Scripts\python.exe scripts\build_data.py data\geometry_workbooks.zip data\photos.zip rebuilt
.\.training\Scripts\python.exe scripts\train_photos.py --work photo-training
```

The original geometry workbook ZIP is included as `data/geometry_workbooks.zip`. The importer accepts either the original nested photo download or the included inner archive. The first script writes a fresh database, photo archive, priority model and scores to `rebuilt`. The second uses the distributed project's indexed photos. It writes matched files, training runs, checkpoints and export files to `photo-training`. Both scripts use a new output directory to protect existing visits and model files. On a GPU, add `--device 0` to the training command. Random seed 42 is used; exact training results can vary by platform.

The photo detector starts from pretrained YOLOv8n. It trains for six epochs at 256 pixels and then fine-tunes for ten epochs at 352 pixels. Each stage uses its best validation checkpoint. The deployable network is exported in ONNX format and runs through OpenCV on the CPU, with letterboxing, per-group suppression and a display threshold selected on the 606 validation images. The threshold maximizes micro-F1 for same-group boxes at IoU 0.50 on a fixed grid from 0.05 to 0.50. For this checkpoint the selected threshold is 0.15. The local app requires neither a model download nor PyTorch. `models/photo_metrics.json` reports the selected checkpoint’s held-out detection benchmarks. `models/display_metrics.json` evaluates the exact boxes shown by the web app at its fixed threshold. For those figures, a match needs the same group and intersection-over-union of at least 0.50, counted one-to-one in descending confidence order.

### Original YOLO checkpoint benchmark

The following table describes the original detector. For the deployed two-stage model, per-group results and reproduction commands, see [Photo detector upgrade](PHOTO_DETECTOR_UPGRADE.md).

| Held-out test measure | Result |
| --- | ---: |
| Test photos / annotated areas | 300 / 1,494 |
| mAP50 | 39.3% |
| mAP50–95 | 16.6% |
| Displayed boxes at the validation-selected threshold | 1,443 |
| Displayed boxes matching a labeled area and group | 474 |
| Precision / recall for displayed boxes | 32.8% / 31.7% |

The app can miss annotated areas and mark unrelated areas. Inspectors should visually verify each suggestion. The benchmark precision and recall in `photo_metrics.json` are computed by Ultralytics at its own operating point. The table’s fixed-threshold precision and recall describe the boxes the interface actually displays.

To evaluate the visible boxes again or export your own existing trusted YOLO checkpoint:

```powershell
.\.venv\Scripts\python.exe scripts\score_displayed_boxes.py
.\.training\Scripts\python.exe scripts\train_photos.py --work my-photo-export --existing-weights "C:\path\to\best.pt" --size 416
```

To activate a different export, stop the app, back up the current model files, and copy the new `rail_photo.onnx`, `rail_photo.pt`, `photo_metrics.json` and `display_metrics.json` together into `models`, then restart. The grouped metric names and full confusion matrix for priorities are in `models/priority_metrics.json`.

The supplied YOLO-based model uses the Ultralytics AGPL-3.0 license; the bundled license is in `models/ULTRALYTICS_LICENSE.txt`. Font attribution is in `static/fonts/OFL.txt`.
