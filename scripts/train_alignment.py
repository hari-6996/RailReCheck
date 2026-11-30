"""Train and evaluate the local alignment detector using the reviewed image manifest."""

import argparse
import csv
import hashlib
import json
import sys
import zipfile
from pathlib import Path
from urllib.request import urlopen

import cv2
import numpy as np
from sklearn.neural_network import MLPClassifier

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.alignment import SIZE, GRID, heatmap, hotspot, image_features


def load_photos(archive_path, commons, fetch):
    photos = []
    with (
        zipfile.ZipFile(archive_path) as archive,
        (ROOT / "docs/alignment_annotations.csv").open(encoding="utf8") as f,
    ):
        for row in csv.DictReader(f):
            name = row["member"]
            if name.startswith("commons/"):
                path = commons / Path(name).name
                if not path.exists() and fetch:
                    commons.mkdir(parents=True, exist_ok=True)
                    with urlopen(row["source_url"], timeout=45) as response:
                        raw = response.read()
                    if hashlib.sha256(raw).hexdigest() != row["sha256"]:
                        raise ValueError(f"Unexpected source file for {name}")
                    path.write_bytes(raw)
                raw = path.read_bytes()
            else:
                raw = archive.read(name)
            if hashlib.sha256(raw).hexdigest() != row["sha256"]:
                raise ValueError(f"Unexpected source file for {name}")
            image = cv2.cvtColor(
                cv2.imdecode(np.frombuffer(raw, np.uint8), 1), cv2.COLOR_BGR2RGB
            )
            poly = None
            if row["x1"]:
                x1, y1, x2, y2 = (float(row[k]) for k in ("x1", "y1", "x2", "y2"))
                poly = np.array([[x1, y1], [x2, y1], [x2, y2], [x1, y2]]) * SIZE
            photos.append((row["split"], cv2.resize(image, (SIZE, SIZE)), poly, name))
    return photos


def augment(image, poly, rng):
    m = cv2.getRotationMatrix2D(
        (SIZE / 2, SIZE / 2), rng.uniform(-180, 180), rng.uniform(0.78, 1.22)
    )
    m[:, 2] += rng.uniform(-0.16, 0.16, 2) * SIZE
    if rng.random() < 0.5:
        m[0] *= -1
        m[0, 2] += SIZE - 1
    view = cv2.warpAffine(image, m, (SIZE, SIZE), borderMode=cv2.BORDER_REFLECT_101)
    view = np.clip(
        view * rng.uniform(0.84, 1.14) + rng.uniform(-10, 10), 0, 255
    ).astype(np.uint8)
    return view, None if poly is None else poly @ m[:, :2].T + m[:, 2]


def training_examples(photos, models):
    rng = np.random.default_rng(895)
    xs, ys = [], []
    for group, image, poly, _ in photos:
        if group != "train":
            continue
        for repeat in range(20 if poly is not None else 5):
            sample, points = augment(image, poly, rng) if repeat else (image, poly)
            field = image_features(models, sample)
            if points is None:
                negatives = field.reshape(-1, field.shape[-1])[
                    rng.choice(GRID * GRID, 14, replace=False)
                ]
                xs.append(negatives)
                ys.extend([0] * len(negatives))
                continue
            mid = points.mean(0)
            mask = np.zeros((GRID, GRID), np.uint8)
            for scale, value in [(1.45, 1), (0.72, 2)]:
                polygon = (mid + (points - mid) * scale) / SIZE * GRID - 0.5
                cv2.fillConvexPoly(mask, np.rint(polygon).astype(np.int32), value)
            for value, target in [(2, 1), (0, 0)]:
                rows = field[mask == value]
                if len(rows):
                    sampled = rows[
                        rng.choice(len(rows), min(9, len(rows)), replace=False)
                    ]
                    xs.append(sampled)
                    ys.extend([target] * len(sampled))
    return np.vstack(xs), np.asarray(ys)


def hard_negatives(photos, models, classifier):
    result = []
    xx, yy = np.meshgrid((np.arange(GRID) + 0.5) / GRID, (np.arange(GRID) + 0.5) / GRID)
    for group, image, poly, _ in photos:
        if group != "train":
            continue
        keep = np.ones((GRID, GRID), bool)
        if poly is not None:
            x1, y1 = poly.min(0) / SIZE
            x2, y2 = poly.max(0) / SIZE
            keep = (
                (xx < x1 - 0.07)
                | (xx > x2 + 0.07)
                | (yy < y1 - 0.07)
                | (yy > y2 + 0.07)
            )
        for rotation in range(4):
            field = image_features(models, np.rot90(image, rotation))
            options = np.rot90(field, -rotation)[keep]
            if len(options) >= 6:
                scores = classifier.predict_proba(options)[:, 1]
                result.append(options[np.argsort(scores)[-6:]])
    return np.vstack(result)


def evaluate_split(photos, models, head, split):
    rows = []
    for group, image, poly, name in photos:
        if group != split:
            continue
        score, x, y = hotspot(heatmap(models, image, head))
        hit = (
            poly is not None
            and cv2.pointPolygonTest(
                poly.astype(np.float32), (x * SIZE, y * SIZE), False
            )
            >= 0
        )
        rows.append((score, poly is not None, hit))
    return rows


def counts(rows, t):
    return dict(
        positive_images=sum(p for _, p, _ in rows),
        negative_images=sum(not p for _, p, _ in rows),
        flagged_positive_images=sum(p and s >= t for s, p, _ in rows),
        correctly_located=sum(hit and s >= t for s, _, hit in rows),
        flagged_negative_images=sum(not p and s >= t for s, p, _ in rows),
    )


def threshold_for(validation):
    # This is a human-review screen. Prefer the fewest false flags among cutoffs
    # that localize at least 70% of the positive validation photos.
    scores = sorted(set(s for s, _, _ in validation))
    cuts = [scores[0] - 0.01, scores[-1] + 0.01] + [
        (a + b) / 2 for a, b in zip(scores, scores[1:])
    ]
    candidates = [(cut, counts(validation, cut)) for cut in cuts]
    enough = [
        (cut, d)
        for cut, d in candidates
        if d["correctly_located"] >= 0.7 * d["positive_images"]
    ]
    if enough:
        return max(
            enough,
            key=lambda x: (
                -x[1]["flagged_negative_images"],
                x[1]["correctly_located"],
                x[0],
            ),
        )[0]
    return max(
        candidates,
        key=lambda x: (
            x[1]["correctly_located"],
            -x[1]["flagged_negative_images"],
            x[0],
        ),
    )[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--commons", type=Path, required=True)
    parser.add_argument("--download-commons", action="store_true")
    parser.add_argument("--output", type=Path, default=ROOT / "models")
    opt = parser.parse_args()
    cv2.setNumThreads(2)
    photos = load_photos(opt.archive, opt.commons, opt.download_commons)
    models = ROOT / "models"
    x, y = training_examples(photos, models)
    print("Training samples prepared", len(x), flush=True)
    mlp = MLPClassifier(
        hidden_layer_sizes=(64,),
        alpha=0.06,
        batch_size=256,
        learning_rate_init=0.001,
        max_iter=65,
        random_state=895,
    )
    mlp.fit(x, y)
    extra = hard_negatives(photos, models, mlp)
    mlp.fit(
        np.vstack((x, extra)), np.concatenate((y, np.zeros(len(extra), dtype=y.dtype)))
    )
    head = dict(
        w1=mlp.coefs_[0], b1=mlp.intercepts_[0], w2=mlp.coefs_[1], b2=mlp.intercepts_[1]
    )
    val = evaluate_split(photos, models, head, "val")
    threshold = threshold_for(val)
    head["threshold"] = np.float64(threshold)
    test = evaluate_split(photos, models, head, "test")
    report = dict(
        train_positive_images=sum(
            s == "train" and p is not None for s, _, p, _ in photos
        ),
        train_negative_images=sum(s == "train" and p is None for s, _, p, _ in photos),
        validation=counts(val, threshold),
        test=counts(test, threshold),
    )
    opt.output.mkdir(exist_ok=True, parents=True)
    np.savez_compressed(opt.output / "alignment_head.npz", **head)
    (opt.output / "alignment_metrics.json").write_text(
        json.dumps(report, indent=2) + "\n"
    )
    print(report, flush=True)


if __name__ == "__main__":
    main()
