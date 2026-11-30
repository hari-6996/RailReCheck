"""Estimate visible running-surface condition with RailEval (TTC fold 1)."""
import base64
import io
import threading
from functools import lru_cache

import cv2
import numpy as np
from PIL import Image, ImageOps

MODEL = "RailEval TTC-1 · ONNX v1"
# Short descriptions of the reference scale. These describe the class, not a
# measured defect dimension or a confirmed diagnosis on the uploaded image.
LEVELS = (
    "No visible surface defect",
    "Faint, regularly spaced surface marks",
    "Distinct surface cracks",
    "Cracking with small pits",
    "More pronounced pitting",
    "Isolated patches of surface material loss",
    "Repeated pitting or material loss",
    "Severe surface material loss",
)
_LOCK = threading.Lock()


@lru_cache(maxsize=3)
def network(path):
    return cv2.dnn.readNetFromONNX(str(path))


def forward(directory, name, image):
    blob = cv2.dnn.blobFromImage(image, 1 / 255)
    with _LOCK:
        net = network(directory / f"surface_{name}.onnx")
        net.setInput(blob)
        return net.forward("result").squeeze().copy()


def feature_outputs(directory, image, layers):
    with _LOCK:
        net = network(directory / "surface_cls.onnx")
        net.setInput(cv2.dnn.blobFromImage(image, 1 / 255))
        return [value.copy() for value in net.forward(list(layers))]


def resize_endpoints(image, width, height):
    """Bilinear resampling aligned at the first and last pixel centres."""
    h, w = image.shape[:2]
    x, y = np.meshgrid(np.linspace(0, w - 1, width, dtype=np.float32),
                       np.linspace(0, h - 1, height, dtype=np.float32))
    return cv2.remap(image, x, y, cv2.INTER_LINEAR)


def surface_mask(image, directory):
    small = cv2.resize(image, (512, 512), interpolation=cv2.INTER_LINEAR)
    prediction = forward(directory, "seg", small)
    count, labels, stats, _ = cv2.connectedComponentsWithStats((prediction >= .5).astype(np.uint8))
    if count < 2:
        return None
    largest = 1 + stats[1:, cv2.CC_STAT_AREA].argmax()
    widths = (labels == largest).sum(axis=1) / 512
    # Reject small components, side-on rails, and shapes filling most of the frame.
    if (widths >= .06).mean() < .80 or not .08 <= np.median(widths) <= .65:
        return None
    return prediction


def aligned_crop(image, mask, directory):
    scene = cv2.resize(image, (1600, 1200), interpolation=cv2.INTER_LINEAR)
    binary = resize_endpoints(mask, 1600, 1200) >= .5
    theta = forward(directory, "stn", scene * binary[:, :, None])
    # Original affine_grid uses half-pixel normalisation, then retains 532:1067.
    x = (np.arange(532, 1067, dtype=np.float32) + .5) / 800 - 1
    y = (np.arange(1200, dtype=np.float32) + .5) / 600 - 1
    u, v = np.meshgrid(x, y)
    mx = (theta[0, 0] * u + theta[0, 1] * v + theta[0, 2] + 1) * 800 - .5
    my = (theta[1, 0] * u + theta[1, 1] * v + theta[1, 2] + 1) * 600 - .5
    coverage = cv2.remap(binary.astype(np.uint8), mx, my, cv2.INTER_NEAREST).mean()
    if coverage < .65:
        return None
    return cv2.remap(scene.astype(np.float32), mx, my, cv2.INTER_LINEAR)


def unavailable(reason):
    return dict(state="unavailable", model=MODEL, reason=reason)


def evaluate(directory, data):
    with Image.open(io.BytesIO(data)) as source:
        image = np.asarray(ImageOps.exif_transpose(source).convert("RGB"))
    if min(image.shape[:2]) < 128:
        return unavailable("This image is too small to assess surface detail.")
    gray_preview = cv2.cvtColor(cv2.resize(image, (96, 96)), cv2.COLOR_RGB2GRAY)
    low, high = np.percentile(gray_preview, [5, 95])
    if high - low < 12:
        return unavailable("The photo has too little contrast to distinguish the rail surface.")
    # Try the upright view first. Only retry rotated if localization failed.
    # Selection uses the visible rail mask, never the severity classifier.
    for candidate in (image, np.rot90(image, 3)):
        mask = surface_mask(candidate, directory)
        if mask is None:
            continue
        crop = aligned_crop(candidate, mask, directory)
        if crop is None:
            continue
        pixels = resize_endpoints(crop, 448, 448)
        gray = cv2.cvtColor(pixels, cv2.COLOR_RGB2GRAY)
        if (gray >= 248).mean() > .5 or (gray <= 7).mean() > .5:
            return unavailable("Glare or shadow hides too much detail on the rail surface.")
        grade = int(forward(directory, "cls", pixels).argmax())
        preview = Image.fromarray(np.clip(crop, 0, 255).astype(np.uint8))
        preview.thumbnail((110, 170))
        encoded = io.BytesIO()
        preview.save(encoded, "JPEG", quality=83)
        return dict(state="graded", grade=grade, model=MODEL, description=LEVELS[grade],
                    preview=base64.b64encode(encoded.getvalue()).decode("ascii"))
    return unavailable("The scan could not isolate a continuous view of the top of the rail.")
