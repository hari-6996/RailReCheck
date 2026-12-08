"""Score and adjust YOLO proposals using two views and the pixels inside each box."""

from functools import lru_cache
import threading
import io

import cv2
import joblib
import numpy as np
from PIL import Image
from threadpoolctl import threadpool_limits

_predict_lock = threading.Lock()


def ious(a, b):
    lo = np.maximum(a[:, None, :2], b[None, :, :2])
    hi = np.minimum(a[:, None, 2:], b[None, :, 2:])
    intersect = np.prod(np.maximum(hi - lo, 0), axis=2)
    areas_a = np.prod(a[:, 2:] - a[:, :2], axis=1)
    areas_b = np.prod(b[:, 2:] - b[:, :2], axis=1)
    return intersect / np.maximum(areas_a[:, None] + areas_b - intersect, 1e-9)


def view_proposals(output, rw, rh, left, top, flip):
    scores = output[:, 4:]
    keep = scores.max(axis=1) >= 0.023
    scores, raw = scores[keep], output[keep, :4]
    boxes = np.column_stack((raw[:, :2] - raw[:, 2:] / 2, raw[:, :2] + raw[:, 2:] / 2))
    boxes -= [left, top, left, top]
    boxes /= [rw, rh, rw, rh]
    np.clip(boxes, 0, 1, out=boxes)
    if flip:
        boxes[:, [0, 2]] = 1 - boxes[:, [2, 0]]
    wh = boxes[:, 2:] - boxes[:, :2]
    coords = np.column_stack((boxes[:, :2], wh)).tolist()
    selected, labels = [], []
    # A weaker class can still be valid at a location highlighted by a stronger class.
    for group in range(scores.shape[1]):
        ids = np.asarray(
            cv2.dnn.NMSBoxes(coords, scores[:, group].tolist(), 0.023, 0.55)
        ).flatten()[:40]
        selected.extend(ids)
        labels.extend([group] * len(ids))
    return boxes[selected], scores[selected], np.array(labels, dtype=int)


def visual_features(image, boxes):
    small = cv2.resize(np.asarray(image), (192, 192), interpolation=cv2.INTER_AREA)
    lab = cv2.cvtColor(small, cv2.COLOR_RGB2Lab).astype(np.float32) / 255
    gray = lab[:, :, 0]
    dx = cv2.Sobel(gray, cv2.CV_32F, 1, 0)
    dy = cv2.Sobel(gray, cv2.CV_32F, 0, 1)
    channels = np.dstack((lab, gray * gray, abs(dx), abs(dy), dx * dy))
    integral = cv2.integral(channels, sdepth=cv2.CV_64F)

    def means(corners):
        x, y = np.clip(np.floor(corners[:, :2] * 192).astype(int), 0, 191).T
        r, b = np.clip(np.ceil(corners[:, 2:] * 192).astype(int), 1, 192).T
        return (integral[b, r] - integral[y, r] - integral[b, x] + integral[y, x]) / (
            (r - x) * (b - y)
        )[:, None]

    wh = boxes[:, 2:] - boxes[:, :2]
    values = [
        means(boxes),
        means(np.column_stack((boxes[:, :2] - 0.35 * wh, boxes[:, 2:] + 0.35 * wh))),
    ]
    for row in range(3):
        for col in range(3):
            lo = boxes[:, :2] + wh * [col / 3, row / 3]
            values.append(means(np.column_stack((lo, lo + wh / 3)))[:, [0, 4, 5]])
    return np.column_stack(values)


def proposals(path, data, size):
    from .models import _lock, photo_model

    with Image.open(io.BytesIO(data)) as source:
        image = source.convert("RGB")
    w, h = image.size
    scale = size / max(w, h)
    rw, rh = max(1, round(w * scale)), max(1, round(h * scale))
    left, top = (size - rw) // 2, (size - rh) // 2
    pixels = np.asarray(image.resize((rw, rh), Image.Resampling.BILINEAR))
    views = []
    for flip in (False, True):
        canvas = np.full((size, size, 3), 114, np.uint8)
        canvas[top : top + rh, left : left + rw] = pixels[:, ::-1] if flip else pixels
        blob = cv2.dnn.blobFromImage(canvas, 1 / 255)
        with _lock:
            net = photo_model(path)
            net.setInput(blob)
            raw = net.forward()[0].T
        views.append(view_proposals(raw, rw, rh, left, top, flip))
    boxes, scores, labels = (np.concatenate([v[k] for v in views]) for k in range(3))
    if not len(boxes):
        return boxes, labels, None
    overlaps = ious(boxes, boxes)
    scene = np.broadcast_to(scores.max(axis=0), scores.shape)
    other_strength = np.zeros(len(labels))
    aligned = boxes.copy()
    seam = len(views[0][0])
    own = scores[np.arange(len(labels)), labels]
    for group in np.unique(labels):
        a = np.flatnonzero(labels[:seam] == group)
        b = np.flatnonzero(labels[seam:] == group) + seam
        if not len(a) or not len(b):
            continue
        for here, there in ((a, b), (b, a)):
            ov = overlaps[np.ix_(here, there)]
            best = there[ov.argmax(axis=1)]
            amount = ov.max(axis=1)
            other_strength[here] = amount * own[best]
            good = amount >= 0.45
            aligned[here[good]] = (boxes[here[good]] + boxes[best[good]]) / 2
    wh = aligned[:, 2:] - aligned[:, :2]
    features = np.column_stack(
        (
            labels,
            own,
            other_strength,
            aligned,
            wh,
            scores,
            scene,
            visual_features(image, aligned),
        )
    ).astype(np.float32)
    return aligned, labels, features


@lru_cache(maxsize=1)
def load_refiner(path):
    return joblib.load(path)


def refine(bundle, boxes, labels, features, threshold=None):
    if features is None:
        return []
    with _predict_lock, threadpool_limits(limits=1, user_api="openmp"):
        scores = bundle["classifier"].predict_proba(features)[:, 1]
        offsets = np.column_stack(
            [model.predict(features) for model in bundle["regressors"]]
        )
    return postprocess(bundle, boxes, labels, scores, offsets, threshold)


def postprocess(bundle, boxes, labels, scores, offsets, threshold=None):
    scale = np.tile(boxes[:, 2:] - boxes[:, :2], (1, 2))
    boxes = np.clip(
        boxes + bundle["strength"] * scale * np.clip(offsets, -0.45, 0.45), 0, 1
    )
    output = []
    for group in np.unique(labels):
        cutoff = float(
            threshold if threshold is not None else bundle["thresholds"][group]
        )
        ids = np.flatnonzero((labels == group) & (scores >= cutoff))
        wh = boxes[ids, 2:] - boxes[ids, :2]
        good = (wh > 0).all(axis=1)
        ids, wh = ids[good], wh[good]
        coords = np.column_stack((boxes[ids, :2], wh))
        kept = cv2.dnn.NMSBoxes(
            coords.tolist(), scores[ids].tolist(), max(0, cutoff - 1e-7), 0.5
        )
        for k in np.asarray(kept).flatten():
            x, y, w, h = map(float, coords[k])
            output.append(
                dict(group=int(group), score=float(scores[ids[k]]), x=x, y=y, w=w, h=h)
            )
    return sorted(output, key=lambda b: -b["score"])[:100]
