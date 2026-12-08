"""Fit on train, choose settings on valid, then compare the frozen pipelines on test."""

import argparse
from collections import defaultdict
import hashlib
import json
import multiprocessing as mp
from pathlib import Path
import pickle
import sqlite3
import sys
from zipfile import ZipFile

import joblib
import numpy as np
from sklearn.ensemble import (
    HistGradientBoostingClassifier,
    HistGradientBoostingRegressor,
)
from threadpoolctl import threadpool_limits

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.area_grades import sequence_name
from src.models import detect_base
from src.photo_refinement import proposals, ious, postprocess
from src.photo_review import matched_markings

MODEL = ROOT / "models/rail_photo.onnx"
SIZE = 352
GRID = np.round(np.arange(0.04, 0.81, 0.01), 2)


def collect(item):
    key, member = item
    boxes, groups, features = proposals(MODEL, archive.read(member), SIZE)
    return key, boxes, groups, features


def open_bank():
    global archive
    archive = ZipFile(ROOT / "data/photos.zip")


def cache(items, file, workers):
    with mp.Pool(workers, initializer=open_bank) as pool, file.open("wb") as stream:
        for item in pool.imap(collect, items, chunksize=4):
            pickle.dump(item, stream, protocol=5)


def load(file):
    with file.open("rb") as stream:
        while True:
            try:
                yield pickle.load(stream)
            except EOFError:
                return


def select_train(rows):
    def stem(member):
        return Path(member).name.split(".rf.")[0]

    excluded = {stem(m) for _, m, s in rows if s != "train"}
    choices = defaultdict(list)
    for key, member, split in rows:
        if split == "train" and stem(member) not in excluded:
            choices[stem(member)].append((key, member))
    return [
        min(items, key=lambda x: hashlib.sha256(x[1].encode()).digest())
        for items in choices.values()
    ]


def fit(train, truth):
    blocks, quality, targets = [], [], []
    for key, boxes, groups, feat in train:
        if feat is None:
            continue
        y = np.zeros(len(boxes))
        target = np.zeros_like(boxes)
        for group in np.unique(groups):
            ids = np.flatnonzero(groups == group)
            gt = np.array([r[1:] for r in truth[key] if r[0] == group])
            if not len(gt):
                continue
            overlaps = ious(boxes[ids], gt)
            y[ids] = overlaps.max(axis=1)
            wh = boxes[ids, 2:] - boxes[ids, :2]
            target[ids] = (gt[overlaps.argmax(axis=1)] - boxes[ids]) / np.maximum(
                np.tile(wh, (1, 2)), 1e-6
            )
        quality.append(y)
        targets.append(target)
        blocks.append(feat)
    X, q, delta = (
        np.concatenate(blocks),
        np.concatenate(quality),
        np.concatenate(targets),
    )
    args = dict(
        max_iter=130,
        max_leaf_nodes=23,
        min_samples_leaf=40,
        l2_regularization=4,
        random_state=19,
        early_stopping=False,
        learning_rate=0.09,
    )
    classifier = HistGradientBoostingClassifier(**args).fit(X, q >= 0.48)
    positives = q >= 0.22
    regressors = [
        HistGradientBoostingRegressor(**args).fit(
            X[positives], np.clip(col[positives], -0.55, 0.55)
        )
        for col in delta.T
    ]
    return dict(
        classifier=classifier,
        regressors=regressors,
        strength=0.75,
        thresholds=[0.25] * 10,
    )


def precompute(bundle, records):
    blocks = [feat for _, _, _, feat in records if feat is not None]
    if not blocks:
        return [(k, b, l, np.empty(0), np.empty((0, 4))) for k, b, l, _ in records]
    X = np.concatenate(blocks)
    scores = bundle["classifier"].predict_proba(X)[:, 1]
    offsets = np.column_stack([reg.predict(X) for reg in bundle["regressors"]])
    start = 0
    result = []
    for k, b, l, _ in records:
        stop = start + len(b)
        result.append((k, b, l, scores[start:stop], offsets[start:stop]))
        start = stop
    return result


def metrics(matches, shown, labels):
    return dict(
        matched_boxes=int(matches),
        displayed_boxes=int(shown),
        labeled_boxes=int(labels),
        precision=float(matches / max(1, shown)),
        recall=float(matches / max(1, labels)),
        f1=float(2 * matches / max(1, shown + labels)),
    )


def evaluate(predictions, truth):
    scores = [[] for _ in range(10)]
    targets = np.zeros(10, dtype=int)
    for key, boxes in predictions.items():
        source = truth[key]
        for row in source:
            targets[row[0]] += 1
        matches = matched_markings(boxes, source)
        for n, b in enumerate(boxes, 1):
            scores[b["group"]].append((b["score"], n in matches))
    by_group = [
        metrics(sum(hit for _, hit in a), len(a), n) for a, n in zip(scores, targets)
    ]
    summary = metrics(
        sum(c["matched_boxes"] for c in by_group), sum(map(len, scores)), sum(targets)
    )
    return dict(**summary, images=len(predictions), by_group=by_group), scores


def predict(bundle, prepared, threshold=None):
    return {k: postprocess(bundle, b, l, s, d, threshold) for k, b, l, s, d in prepared}


def tune(bundle, valid, truth):
    best = None
    for strength in (0.0, 0.75, 1.0):
        bundle["strength"] = strength
        low, scores = evaluate(predict(bundle, valid, 0.02), truth)
        cutoffs = []
        for group, pairs in enumerate(scores):
            n = low["by_group"][group]["labeled_boxes"]
            if n < 1 or not pairs:
                cutoffs.append(0.25)
                continue
            s, hit = np.array(pairs).T

            # Balance missed markings and extra highlights within each group.
            # Shrink sparse validation groups towards a common operating point.
            def objective(t):
                pred = s >= t
                return 2 * hit[pred].sum() / max(1, n + pred.sum()) - 0.09 * (
                    45 / (45 + n)
                ) * abs(t - 0.25)

            cutoffs.append(
                float(max(GRID, key=lambda t: (objective(t), -abs(t - 0.25))))
            )
        bundle["thresholds"] = cutoffs
        summary, _ = evaluate(predict(bundle, valid), truth)
        if best is None or summary["f1"] > best[0]:
            best = summary["f1"], strength, cutoffs, summary
    _, bundle["strength"], bundle["thresholds"], summary = best
    return summary


def baseline(items, truth):
    with ZipFile(ROOT / "data/photos.zip") as bank:
        pred = {k: detect_base(MODEL, bank.read(m), 0.15) for k, m in items}
    return evaluate(pred, truth)[0]


def ranked_metrics(predictions, truth):
    """101-point interpolated AP with score-order matching and max 100 boxes/image."""
    thresholds = np.arange(50, 96, 5) / 100
    ranked = [[] for _ in range(10)]
    support = np.zeros(10, dtype=int)
    for key, boxes in predictions.items():
        for group in range(10):
            ref = np.asarray([r[1:] for r in truth[key] if r[0] == group])
            support[group] += len(ref)
            proposed = [b for b in boxes if b["group"] == group]
            if not proposed:
                continue
            hit = np.zeros((len(proposed), len(thresholds)), dtype=bool)
            if len(ref):
                coords = np.asarray(
                    [
                        [b["x"], b["y"], b["x"] + b["w"], b["y"] + b["h"]]
                        for b in proposed
                    ]
                )
                ov = ious(coords, ref)
                for col, t in enumerate(thresholds):
                    claimed = np.zeros(len(ref), dtype=bool)
                    for i, match in enumerate(ov):
                        idx = int(np.argmax(np.where(claimed, -1, match)))
                        if not claimed[idx] and match[idx] >= t:
                            hit[i, col] = True
                            claimed[idx] = True
            ranked[group].extend(zip([b["score"] for b in proposed], hit))
    per_class = {}
    for group, n in enumerate(support):
        if not n:
            continue
        sequence = sorted(ranked[group], key=lambda item: -item[0])
        ap = np.zeros(len(thresholds))
        if sequence:
            tp = np.cumsum([x[1] for x in sequence], axis=0)
            precision = tp / np.arange(1, len(tp) + 1)[:, None]
            precision = np.maximum.accumulate(precision[::-1], axis=0)[::-1]
            for col in range(len(thresholds)):
                indices = np.searchsorted(tp[:, col] / n, np.linspace(0, 1, 101))
                ap[col] = np.r_[precision[:, col], 0][indices].mean()
        per_class[group] = dict(ap50=float(ap[0]), ap50_95=float(ap.mean()))
    return dict(
        map50=float(np.mean([v["ap50"] for v in per_class.values()])),
        map50_95=float(np.mean([v["ap50_95"] for v in per_class.values()])),
        by_group=per_class,
    )


def run(work, workers, mode):
    with sqlite3.connect(ROOT / "data/railrecheck.sqlite") as db:
        rows = db.execute("SELECT id,member,split FROM photos ORDER BY id").fetchall()
        truth = defaultdict(list)
        for k, *row in db.execute(
            "SELECT photo,class_id,cx-width/2,cy-height/2,cx+width/2,cy+height/2 FROM annotations ORDER BY rowid"
        ):
            truth[k].append(row)
    train = select_train(rows)
    items = {s: [(k, m) for k, m, part in rows if part == s] for s in ("valid", "test")}
    work.mkdir(parents=True, exist_ok=True)
    model = work / "photo_refiner.joblib"
    val_report = work / "validation.json"
    if mode == "train":
        for split, data in (("train", train), ("valid", items["valid"])):
            cache(data, work / (split + ".pkl"), workers)
    if mode in ("train", "fit-cache"):
        bundle = fit(load(work / "train.pkl"), truth)
        valid = precompute(bundle, list(load(work / "valid.pkl")))
        after = tune(bundle, valid, truth)
        before = baseline(items["valid"], truth)
        joblib.dump(bundle, model, compress=3)
        val_report.write_text(
            json.dumps(
                dict(
                    train_images=len(train),
                    validation=dict(before=before, after=after),
                    strength=bundle["strength"],
                    thresholds=bundle["thresholds"],
                ),
                indent=2,
            )
        )
        print("Validation F1", before["f1"], "->", after["f1"], flush=True)
        return
    bundle = joblib.load(model)
    cache(items["test"], work / "test.pkl", workers)
    prepared = precompute(bundle, list(load(work / "test.pkl")))
    pred = predict(bundle, prepared)
    after, _ = evaluate(pred, truth)
    before = baseline(items["test"], truth)
    report = json.loads(val_report.read_text())
    sequences = {
        s: {sequence_name(m) for _, m, p in rows if p == s}
        for s in ("train", "valid", "test")
    }
    report.update(
        test=dict(before=before, after=after),
        test_sequences=len(sequences["test"]),
        test_sequences_also_in_train=len(sequences["test"] & sequences["train"]),
        test_sequences_also_in_valid=len(sequences["test"] & sequences["valid"]),
        refiner_sha256=hashlib.sha256(model.read_bytes()).hexdigest(),
        base_sha256=hashlib.sha256(MODEL.read_bytes()).hexdigest(),
    )
    with ZipFile(ROOT / "data/photos.zip") as bank:
        low_baseline = {
            k: detect_base(MODEL, bank.read(m), 0.001) for k, m in items["test"]
        }
    report["ranking"] = dict(
        before=ranked_metrics(low_baseline, truth),
        after=ranked_metrics(predict(bundle, prepared, 0.001), truth),
    )
    excluded = sequences["valid"] | sequences["train"]
    unseen = [(k, m) for k, m in items["test"] if sequence_name(m) not in excluded]
    if unseen:
        report["unseen_sequences"] = dict(
            sequences=len({sequence_name(m) for _, m in unseen}),
            before=baseline(unseen, truth),
            after=evaluate({k: pred[k] for k, _ in unseen}, truth)[0],
        )
    (work / "photo_refinement_report.json").write_text(json.dumps(report, indent=2))
    print("Test F1", before["f1"], "->", after["f1"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["train", "fit-cache", "test"])
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    with threadpool_limits(limits=2):
        run(args.work, args.workers, args.mode)
