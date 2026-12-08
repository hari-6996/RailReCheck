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
from src.photo_review import matched_markings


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
            pairs = matched_markings(boxes, source)
            for number, box in enumerate(boxes, start=1):
                matched = number in pairs
                for threshold in thresholds:
                    if threshold is None or box["score"] >= threshold:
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
    if json.loads((model.parent / "photo_metrics.json").read_text()).get("refinement_model"):
        raise ValueError("Use train_photo_refiner.py train to fit the per-group display thresholds.")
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
    if info.get("refinement_model"):
        result = score_thresholds(model, "test", [None])[0]
        result.pop("confidence_threshold")
        from src.photo_refinement import load_refiner
        result["class_thresholds"] = load_refiner(model.parent / info["refinement_model"])["thresholds"]
        report = model.parent / "photo_refinement_report.json"
        if report.is_file():
            audit = json.loads(report.read_text())
            result["before"] = audit["test"]["before"]
            result["ranking"] = audit["ranking"]
        return result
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
