"""Evaluate boxes visible in the interface with same-group IoU >= 0.50 on the supplied test set."""

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.models import detect


def overlap(b, a):
    x1, y1, x2, y2 = a
    bx, by, bw, bh = b["x"], b["y"], b["w"], b["h"]
    intersection = max(0, min(bx + bw, x2) - max(bx, x1)) * max(
        0, min(by + bh, y2) - max(by, y1)
    )
    union = bw * bh + (x2 - x1) * (y2 - y1) - intersection
    return intersection / union if union else 0


def score_thresholds(model, split, thresholds):
    labeled = images = 0
    displayed = {t: 0 for t in thresholds}
    found = {t: 0 for t in thresholds}
    with (
        sqlite3.connect(ROOT / "data/railrecheck.sqlite") as db,
        ZipFile(ROOT / "data/photos.zip") as bank,
    ):
        for key, member in db.execute(
            "SELECT id,member FROM photos WHERE split=? ORDER BY id", (split,)
        ):
            source = db.execute(
                "SELECT class_id,cx-width/2,cy-height/2,cx+width/2,cy+height/2 FROM annotations WHERE photo=?",
                (key,),
            ).fetchall()
            boxes = detect(model, bank.read(member), threshold=min(thresholds))
            images += 1
            labeled += len(source)
            claimed = set()
            for box in boxes:
                eligible = [
                    (overlap(box, row[1:]), idx)
                    for idx, row in enumerate(source)
                    if row[0] == box["group"] and idx not in claimed
                ]
                best, idx = max(eligible, default=(0, -1))
                matched = best >= 0.5
                if matched:
                    claimed.add(idx)
                for threshold in thresholds:
                    if box["score"] >= threshold:
                        displayed[threshold] += 1
                        found[threshold] += int(matched)
    return [
        dict(
            confidence_threshold=t,
            iou_threshold=0.50,
            images=images,
            labeled_boxes=labeled,
            displayed_boxes=displayed[t],
            matched_boxes=found[t],
            precision=found[t] / displayed[t] if displayed[t] else 0,
            recall=found[t] / labeled if labeled else 0,
            f1=2 * found[t] / (displayed[t] + labeled) if displayed[t] + labeled else 0,
        )
        for t in thresholds
    ]


def calibrate(model):
    # Fix the operating point using only the supplied validation split.
    grid = [0.05, 0.075, 0.10, 0.125, 0.15, 0.175, 0.20, 0.25, 0.30, 0.40, 0.50]
    validation = score_thresholds(model, "valid", grid)
    best = max(validation, key=lambda r: (r["f1"], r["confidence_threshold"]))
    path = model.parent / "photo_metrics.json"
    info = json.loads(path.read_text())
    info["display_threshold"] = best["confidence_threshold"]
    info["display_validation"] = validation
    path.write_text(json.dumps(info, indent=2) + "\n")
    return best


def score(model):
    info = json.loads((model.parent / "photo_metrics.json").read_text())
    threshold = info.get("display_threshold", 0.25)
    return score_thresholds(model, "test", [threshold])[0]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=ROOT / "models/rail_photo.onnx")
    parser.add_argument("--out", type=Path)
    parser.add_argument(
        "--calibrate",
        action="store_true",
        help="Select the display threshold using validation images and save it beside this model.",
    )
    args = parser.parse_args()
    if args.calibrate:
        print("Validation operating point:", calibrate(args.model))
    result = json.dumps(score(args.model), indent=2)
    if args.out:
        args.out.write_text(result + "\n")
    print(result)
