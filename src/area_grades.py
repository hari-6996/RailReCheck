"""Learn area grades only from independently verified marks in the local archive."""

import hashlib
import io
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import PurePosixPath

import numpy as np
from PIL import Image
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import confusion_matrix, f1_score
from sklearn.neighbors import NearestNeighbors
from sklearn.preprocessing import StandardScaler

from .railhead import features as texture_features

LEVELS = ("Minor", "Moderate", "Severe")
CLEAR = "No visible defect"
OPTIONS = (*LEVELS, CLEAR, "Cannot tell")
LATEST = """SELECT a.* FROM area_grade_labels a JOIN
            (SELECT max(id) id FROM area_grade_labels GROUP BY sample_key) v ON v.id=a.id"""


def sequence_name(member):
    stem = PurePosixPath(member).name.lower().split(".rf.")[0]
    stem = re.sub(r"(?:_jp[e]?g|_png|\.jpe?g|\.png)$", "", stem)
    # Roboflow copies and numbered frames share a sequence regardless of their archive split.
    return re.sub(r"[-_]\d+$", "", stem) or stem


def partition(sequence):
    value = int.from_bytes(hashlib.sha256(sequence.encode()).digest()[:4], "big")
    return "Test" if value % 4 == 0 else "Training"


def crop(data, box):
    with Image.open(io.BytesIO(data)) as img:
        w, h = img.size
        left, top = int(w * box["x"]), int(h * box["y"])
        right = min(w, max(left + 1, math.ceil(w * (box["x"] + box["w"]))))
        bottom = min(h, max(top + 1, math.ceil(h * (box["y"] + box["h"]))))
        return img.crop((left, top, right, bottom)).convert("RGB"), (
            left,
            top,
            right,
            bottom,
        )


def describe(image):
    sample = np.asarray(image.resize((96, 96), Image.Resampling.BILINEAR))
    color = np.percentile(sample, [10, 50, 90], axis=(0, 1)).ravel() / 255
    return np.concatenate((texture_features(sample), color)).astype("<f4")


def identity(photo_hash, bounds, image):
    coords = ",".join(map(str, bounds))
    key = f"{photo_hash}:{coords}"
    content = hashlib.sha256(
        f"{image.width}x{image.height}:".encode() + image.tobytes()
    ).hexdigest()
    return key, content


def load_labels(connection, *, include_features=True):
    # Distinct photos may contain an identical crop. Skip ambiguous grades or split conflicts.
    grouped = defaultdict(list)
    photo_partitions = defaultdict(set)
    for file_hash, seq in connection.execute(
        """SELECT DISTINCT substr(sample_key,1,instr(sample_key,':')-1),sequence_name FROM area_grade_labels"""
    ):
        photo_partitions[file_hash].add(partition(seq))
    fields = "id,sample_key,crop_hash,sequence_name,detector_class,grade"
    if include_features:
        fields += ",features"
    for row in connection.execute("SELECT " + fields + " FROM (" + LATEST + ")"):
        grouped[row["crop_hash"]].append(row)
    result = []
    for copies in grouped.values():
        decisions = {row["grade"] for row in copies}
        splits = {partition(row["sequence_name"]) for row in copies}
        kinds = {row["detector_class"] for row in copies}
        if any(
            len(photo_partitions[r["sample_key"].split(":")[0]]) > 1 for r in copies
        ):
            continue
        if (
            len(decisions) == len(splits) == len(kinds) == 1
            and copies[0]["grade"] != "Cannot tell"
        ):
            result.append(max(copies, key=lambda row: row["id"]))
    return result


def progress(labels):
    counts = Counter((partition(r["sequence_name"]), r["grade"]) for r in labels)
    sequence_counts = {
        part: len(
            {
                r["sequence_name"]
                for r in labels
                if partition(r["sequence_name"]) == part
            }
        )
        for part in ("Training", "Test")
    }
    missing = [
        f"{grade} in {part.lower()}"
        for part in ("Training", "Test")
        for grade in LEVELS
        if not counts[part, grade]
    ]
    if sequence_counts["Training"] < 2:
        missing.append("two different training sequences")
    return {
        "counts": {
            g: [counts["Training", g], counts["Test", g]] for g in (*LEVELS, CLEAR)
        },
        "total": len(labels),
        "sequences": sequence_counts,
        "missing": missing,
    }


def features_for(rows):
    return np.stack([np.frombuffer(row["features"], dtype="<f4") for row in rows])


def screen(weights, vector, kind):
    if int(kind) not in weights["seen"]:
        return None
    x = (vector - weights["mean"]) / weights["scale"]
    refs = weights["refs"][weights["kinds"] == int(kind)]
    if not len(refs) or np.min(np.linalg.norm(refs - x, axis=1)) > float(
        weights["radius"]
    ):
        return None
    scores = weights["coef"] @ x + weights["intercept"]
    probs = np.exp(scores - scores.max())
    probs /= probs.sum()
    best = int(probs.argmax())
    if probs[best] < 0.55:
        return None
    grade = str(weights["classes"][best])
    return grade if f"{int(kind)}:{grade}" in weights["supported"] else None


def fit(labels):
    status = progress(labels)
    if status["missing"]:
        raise ValueError("Still needed: " + ", ".join(status["missing"]) + ".")
    train = [r for r in labels if partition(r["sequence_name"]) == "Training"]
    test = [r for r in labels if partition(r["sequence_name"]) == "Test"]
    scaler = StandardScaler()
    x = scaler.fit_transform(features_for(train))
    truth = [r["grade"] for r in train]
    classifier = LogisticRegression(
        class_weight="balanced", C=0.35, max_iter=1000, random_state=61
    ).fit(x, truth)
    kinds = np.asarray([r["detector_class"] for r in train], dtype=int)
    groups = np.asarray([r["sequence_name"] for r in train])
    distances = []
    for group in np.unique(groups):
        # Reference distance comes only from other training sequences.
        neighbors = NearestNeighbors(n_neighbors=1).fit(x[groups != group])
        distances.extend(neighbors.kneighbors(x[groups == group])[0].ravel())
    weights = {
        "classes": classifier.classes_,
        "coef": classifier.coef_,
        "intercept": classifier.intercept_,
        "mean": scaler.mean_,
        "scale": scaler.scale_,
        "refs": x,
        "kinds": kinds,
        "seen": np.unique(kinds),
        "radius": np.asarray(max(1e-5, np.quantile(distances, 0.95))),
    }
    supported = {f"{r['detector_class']}:{r['grade']}" for r in train}
    weights["supported"] = np.array(sorted(supported), dtype="U80")
    test_y = [r["grade"] for r in test]
    raw = classifier.predict(scaler.transform(features_for(test))).tolist()
    displayed = [
        screen(weights, vec, r["detector_class"])
        for vec, r in zip(features_for(test), test)
    ]
    names = [g for g in (*LEVELS, CLEAR) if g in set(truth + test_y)]
    common = Counter(truth).most_common(1)[0][0]
    macro = f1_score(test_y, raw, labels=names, average="macro", zero_division=0)
    baseline = f1_score(
        test_y, [common] * len(test), labels=names, average="macro", zero_division=0
    )
    report = {
        "training": len(train),
        "test": len(test),
        "classes": names,
        "macro": float(macro),
        "baseline": float(baseline),
        "confusion": confusion_matrix(test_y, raw, labels=names).tolist(),
        "displayed": sum(v is not None for v in displayed),
        "correct": sum(y == p for y, p in zip(test_y, displayed)),
        "severe_total": test_y.count("Severe"),
        "severe_found": sum(y == p == "Severe" for y, p in zip(test_y, displayed)),
        "enabled": bool(
            macro > baseline and any(y == p for y, p in zip(test_y, displayed))
        ),
        "sequences": status["sequences"],
    }
    buf = io.BytesIO()
    np.savez_compressed(buf, **weights)
    return report, buf.getvalue()


def estimate(connection, image, kind):
    row = connection.execute("""SELECT m.*, (SELECT max(id) FROM area_grade_labels) AS current_revision
                               FROM area_grade_model m WHERE singleton=1""").fetchone()
    if not row:
        return {"state": "waiting", "title": "Awaiting verified training grades"}
    if row["revision"] != row["current_revision"]:
        return {"state": "waiting", "title": "Updated grades are ready for retraining"}
    if not json.loads(row["report"])["enabled"]:
        return {"state": "review", "title": "More training evidence needed"}
    with np.load(io.BytesIO(row["weights"]), allow_pickle=False) as weights:
        grade = screen(weights, describe(image), kind)
        if grade is None:
            return {"state": "review", "title": "Cannot tell from this area"}
        handles_clear = f"{int(kind)}:{CLEAR}" in weights["supported"]
    return {"state": "prediction", "title": grade, "conditional": not handles_clear}
