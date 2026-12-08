import io
import json
import threading
from functools import lru_cache
from zipfile import ZipFile

from PIL import Image, ImageOps, UnidentifiedImageError

_lock = threading.Lock()


@lru_cache(maxsize=2)
def bank(path):
    return ZipFile(path)


@lru_cache(maxsize=1)
def priority_model(path):
    import joblib

    return joblib.load(path)


def priority(path, form):
    import pandas as pd

    fields = dict(
        defect_type=form["kind"],
        track_class=form["track_class"],
        amplitude=form["amplitude"],
        length_ft=form["feet"],
    )
    return str(priority_model(path).predict(pd.DataFrame([fields]))[0])


def prepare_photo(file):
    try:
        file.seek(0, 2)
        if file.tell() > 9 * 1024 * 1024:
            raise ValueError("Choose a photo under 9 MB.")
        file.seek(0)
        with Image.open(file) as source:
            if source.format not in {"JPEG", "PNG", "WEBP"}:
                raise ValueError("Choose a JPG, PNG or WebP photo.")
            if source.width * source.height > 24_000_000:
                raise ValueError("Choose a photo under 24 megapixels.")
            clean = ImageOps.exif_transpose(source).convert("RGB")
            clean.thumbnail((1920, 1920))
            output = io.BytesIO()
            clean.save(output, format="JPEG", quality=92)
            return output.getvalue()
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
        raise ValueError("This file could not be opened as a photo.") from exc


@lru_cache(maxsize=1)
def photo_model(path):
    import cv2

    cv2.setNumThreads(2)
    return cv2.dnn.readNetFromONNX(str(path))


def detect(path, data, threshold=None):
    settings = json.loads((path.parent / "photo_metrics.json").read_text())
    if settings.get("refinement_model"):
        from .photo_refinement import load_refiner, proposals, refine
        bundle = load_refiner(path.parent / settings["refinement_model"])
        boxes, groups, features = proposals(path, data, settings["size"])
        return refine(bundle, boxes, groups, features, threshold)
    return detect_base(path, data, threshold)


def detect_base(path, data, threshold=None):
    """Run a square letterboxed YOLOv8 ONNX model and undo padding before display."""
    import cv2
    import numpy as np

    settings = json.loads((path.parent / "photo_metrics.json").read_text())
    size = settings["size"]
    if threshold is None:
        threshold = settings.get("display_threshold", 0.25)
    with Image.open(io.BytesIO(data)) as source:
        image = source.convert("RGB")
    w, h = image.size
    scale = min(size / w, size / h)
    rw, rh = max(1, round(w * scale)), max(1, round(h * scale))
    left, top = (size - rw) // 2, (size - rh) // 2
    canvas = Image.new("RGB", (size, size), (114, 114, 114))
    canvas.paste(image.resize((rw, rh), Image.Resampling.BILINEAR), (left, top))
    blob = cv2.dnn.blobFromImage(np.asarray(canvas), 1 / 255, (size, size))
    with _lock:
        model = photo_model(path)
        model.setInput(blob)
        output = model.forward()[0].T
    scores = output[:, 4:]
    labels = scores.argmax(axis=1)
    confidence = scores.max(axis=1)
    boxes = []
    for label in np.unique(labels[confidence >= threshold]):
        mask = (labels == label) & (confidence >= threshold)
        coordinates = output[mask, :4].copy()
        coordinates[:, :2] -= coordinates[:, 2:] / 2
        values = confidence[mask]
        kept = cv2.dnn.NMSBoxes(
            coordinates.tolist(), values.tolist(), max(0.0, threshold - 1e-6), 0.7
        )
        for idx in np.asarray(kept).flatten():
            x, y, bw, bh = coordinates[idx].tolist()
            x1, y1 = max(0, (x - left) / rw), max(0, (y - top) / rh)
            x2, y2 = min(1, (x + bw - left) / rw), min(1, (y + bh - top) / rh)
            if x2 > x1 and y2 > y1:
                boxes.append(
                    dict(
                        group=int(label),
                        score=float(values[idx]),
                        x=x1,
                        y=y1,
                        w=x2 - x1,
                        h=y2 - y1,
                    )
                )
    return sorted(boxes, key=lambda b: -b["score"])[:100]
