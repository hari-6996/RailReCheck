"""Reproduce the two training stages, export the best validation checkpoint and score it on the supplied test split."""

import argparse
import json
import shutil
import sqlite3
from pathlib import Path
from zipfile import ZipFile

import torch
from ultralytics import YOLO
from ultralytics.models.yolo.detect import DetectionTrainer

ROOT = Path(__file__).resolve().parents[1]


class CPUTrainer(DetectionTrainer):
    def setup_model(self):
        model = super().setup_model()
        torch.set_num_threads(4)
        return model


def prepare_data(work):
    target = work / "photos"
    target.mkdir(parents=True, exist_ok=True)
    for split in ("train", "valid", "test"):
        for folder in ("labels", "images"):
            (target / split / folder).mkdir(parents=True, exist_ok=True)
    with (
        sqlite3.connect(ROOT / "data/railrecheck.sqlite") as db,
        ZipFile(ROOT / "data/photos.zip") as archive,
    ):
        for member, split in db.execute("SELECT member,split FROM photos"):
            label = member.replace("/images/", "/labels/").rsplit(".", 1)[0] + ".txt"
            for source, folder in [(member, "images"), (label, "labels")]:
                output = target / split / folder / Path(source).name
                with archive.open(source) as inp, output.open("wb") as out:
                    shutil.copyfileobj(inp, out)
    config = target / "data.yaml"
    names = [f"class_{n}" for n in range(10)]
    config.write_text(
        "path: "
        + json.dumps(target.resolve().as_posix())
        + "\ntrain: train/images\nval: valid/images\ntest: test/images\nnames: "
        + json.dumps(names)
        + "\n"
    )
    return config


def train(config, weights, size, epochs, freeze, rate, work, name, device):
    model = YOLO(str(weights))
    trainer = CPUTrainer if device == "cpu" else None
    result = model.train(
        trainer=trainer,
        data=str(config),
        imgsz=size,
        epochs=epochs,
        batch=16,
        workers=2,
        freeze=freeze,
        optimizer="AdamW",
        lr0=rate,
        device=device,
        amp=False,
        plots=False,
        mosaic=0.0,
        close_mosaic=0,
        warmup_epochs=0.5,
        seed=42,
        save_period=1,
        verbose=False,
        project=str(work / "runs"),
        name=name,
        cache=False,
    )
    return Path(model.trainer.best), float(result.box.map)


def export_evaluate(weights, size, config, output, device):
    output.mkdir(parents=True, exist_ok=True)
    checkpoint = output / "rail_photo.pt"
    shutil.copyfile(weights, checkpoint)
    model = YOLO(str(checkpoint))
    result = model.export(
        format="onnx",
        imgsz=size,
        simplify=False,
        opset=13,
        dynamic=False,
        batch=1,
        device="cpu",
        nms=False,
    )
    target = output / "rail_photo.onnx"
    if Path(result).resolve() != target.resolve():
        shutil.copyfile(result, target)
    scores = model.val(
        data=str(config),
        imgsz=size,
        split="test",
        batch=12,
        device=device,
        workers=0,
        plots=False,
        verbose=False,
        rect=False,
        project=str(output / "evaluation"),
        name="test",
    )
    info = dict(
        size=size,
        train=6681,
        valid=606,
        test=300,
        boxes=1494,
        precision=float(scores.box.mp),
        recall=float(scores.box.mr),
        map50=float(scores.box.map50),
        map50_95=float(scores.box.map),
    )
    (output / "photo_metrics.json").write_text(json.dumps(info, indent=2))
    return info


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--work",
        type=Path,
        required=True,
        help="New directory for training data, output and checkpoints.",
    )
    p.add_argument("--initial", default="yolov8n.pt", help="Initial COCO checkpoint.")
    p.add_argument(
        "--existing-weights",
        type=Path,
        help="Export and evaluate this trusted local project checkpoint instead of training.",
    )
    p.add_argument(
        "--size",
        type=int,
        default=352,
        help="Square inference size for an existing checkpoint.",
    )
    p.add_argument("--device", default="cpu")
    args = p.parse_args()
    args.work = args.work.resolve()
    if args.work.exists():
        p.error("Choose a new output directory.")
    if args.size < 32 or args.size % 32:
        p.error("Choose a positive multiple of 32 for the image size.")
    if args.existing_weights and not args.existing_weights.is_file():
        p.error("The existing checkpoint was not found.")
    cfg = prepare_data(args.work)
    torch.set_num_threads(4)
    if args.existing_weights:
        best, size = args.existing_weights, args.size
    else:
        first, base_score = train(
            cfg, args.initial, 256, 6, 10, 0.002, args.work, "field", args.device
        )
        second, refined_score = train(
            cfg, first, 352, 10, 4, 0.001, args.work, "refine", args.device
        )
        best, size = (second, 352) if refined_score >= base_score else (first, 256)
    from score_displayed_boxes import calibrate, score

    export_dir = args.work / "export"
    print(export_evaluate(best, size, cfg, export_dir, args.device))
    exported = export_dir / "rail_photo.onnx"
    print("Validation operating point:", calibrate(exported))
    (export_dir / "display_metrics.json").write_text(
        json.dumps(score(exported), indent=2) + "\n"
    )
