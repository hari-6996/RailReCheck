"""Locate visible gaps, abrupt lateral shifts, and bends in inspection photos."""

import io
from functools import lru_cache

import cv2
import numpy as np
from PIL import Image, ImageOps

from .surface_grade import feature_outputs

SIZE = 320
GRID = 20
LAYERS = tuple(f"/layer{i}/layer{i}.1/relu_1/Relu_output_0" for i in (2, 3, 4))


def image_features(directory, image):
    responses = feature_outputs(directory, cv2.resize(image, (SIZE, SIZE)), LAYERS)
    stages = []
    for response in responses:
        grid = response[0].transpose(1, 2, 0)
        if grid.shape[0] == GRID * 2:
            grid = grid.reshape(GRID, 2, GRID, 2, -1).mean(axis=(1, 3))
        elif grid.shape[0] == GRID // 2:
            grid = np.repeat(np.repeat(grid, 2, axis=0), 2, axis=1)
        stages.append(
            grid / np.maximum(np.linalg.norm(grid, axis=2, keepdims=True), 1e-6)
        )
    return np.concatenate(stages, axis=2)


@lru_cache(maxsize=2)
def weights(directory):
    with np.load(directory / "alignment_head.npz", allow_pickle=False) as file:
        return {key: file[key] for key in file.files}


def view_scores(directory, image, head, rotations):
    maps = []
    for rotation in rotations:
        features = image_features(directory, np.rot90(image, rotation))
        # OpenCV GEMM uses the CPU thread budget already configured by the detector.
        features = features.reshape(GRID * GRID, -1)
        hidden = np.maximum(cv2.gemm(features, head["w1"], 1, None, 0) + head["b1"], 0)
        logits = cv2.gemm(hidden, head["w2"], 1, None, 0) + head["b2"]
        maps.append(np.rot90(logits.reshape(GRID, GRID), -rotation))
    return np.mean(maps, axis=0)


def heatmap(directory, image, head):
    square = cv2.resize(image, (SIZE, SIZE))
    full = view_scores(directory, square, head, (0, 1, 2, 3))
    local = np.zeros_like(full)
    counts = np.zeros_like(full)
    # Four overlapping closer views help localize smaller defects in a wide shot.
    side = 14
    for row in (0, GRID - side):
        for col in (0, GRID - side):
            yr = slice(row * SIZE // GRID, (row + side) * SIZE // GRID)
            xr = slice(col * SIZE // GRID, (col + side) * SIZE // GRID)
            closer = view_scores(directory, square[yr, xr], head, (0, 1))
            region = np.s_[row : row + side, col : col + side]
            local[region] += cv2.resize(closer, (side, side))
            counts[region] += 1
    return cv2.GaussianBlur(0.55 * full + 0.45 * local / counts, (3, 3), 0.55)


def hotspot(scores):
    row, col = np.unravel_index(np.argmax(scores), scores.shape)
    return float(scores[row, col]), (float(col) + 0.5) / GRID, (float(row) + 0.5) / GRID


def evaluate(directory, data):
    with Image.open(io.BytesIO(data)) as source:
        image = np.asarray(ImageOps.exif_transpose(source).convert("RGB"))
    if min(image.shape[:2]) < 96:
        return dict(
            state="inconclusive",
            reason="The photo is too small to check the rail edges.",
        )
    gray = cv2.cvtColor(cv2.resize(image, (128, 128)), cv2.COLOR_RGB2GRAY)
    low, high = np.percentile(gray, [5, 95])
    if high - low < 16:
        return dict(
            state="inconclusive",
            reason="There is too little contrast to see the rail edges.",
        )
    head = weights(directory)
    score, cx, cy = hotspot(heatmap(directory, image, head))
    if score < head["threshold"].item():
        return dict(state="unflagged")
    radius = 0.14
    x, y = max(0, cx - radius), max(0, cy - radius)
    return dict(
        state="flagged",
        region=dict(x=x, y=y, w=min(1, cx + radius) - x, h=min(1, cy + radius) - y),
    )
