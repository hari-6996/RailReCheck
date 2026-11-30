"""Four image patterns learned from top-down railhead photos."""
import io
from functools import lru_cache

import cv2
import joblib
import numpy as np
from PIL import Image

CLASSES = ("Healthy", "Joint", "Squats", "SSquats")
LABELS = ("No squat pattern", "Rail joint pattern", "Squat pattern", "Severe squat pattern")
ACTIONS = (
    "Review the other visible components separately. This estimate covers the rail’s running surface.",
    "Check the joint inspection report to assess its condition.",
    "Ask the inspector to confirm the surface mark and record its dimensions at this location.",
    "Send the photo and its location to the responsible engineer for a priority review and field confirmation.",
)
EXAMPLES = {"surface":"Clear surface", "joint":"Rail joint", "squat":"Squat", "severe":"Severe squat"}
GRADES = {
    "Minor":"Keep this observation with the photo for comparison at the next inspection.",
    "Moderate":"Ask the assigned engineer to review the mark and request a measurement for this location.",
    "Severe":"Flag this observation for the responsible engineer to confirm at the site.",
    "Cannot tell":"Request another view or the field inspection report for this spot.",
}


def pixels(data):
    with Image.open(io.BytesIO(data)) as im:
        w, h = im.size
        sample = np.asarray(im.convert("RGB").resize((96,96), Image.Resampling.BILINEAR))
    return sample, w, h


def features(sample):
    gray = cv2.cvtColor(sample, cv2.COLOR_RGB2GRAY).astype(np.float32) / 255
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1)
    dark = np.maximum(cv2.GaussianBlur(gray, (0,0), 6) - gray, 0)
    parts = []
    for value in (gray, np.abs(gx), np.abs(gy), dark):
        tiles = value.reshape(4,24,4,24).transpose(0,2,1,3).reshape(16,-1)
        parts.extend((tiles.mean(1), tiles.std(1), np.percentile(tiles,95,axis=1),
                      np.percentile(value.mean(0), [5,25,50,75,95,100]),
                      np.percentile(value.mean(1), [5,25,50,75,95,100])))
    for columns in np.array_split(gray,8,axis=1):
        parts.append(np.percentile(columns,[2,10,25,50,75,95]))
    magnitude = np.hypot(gx,gy)
    direction = (np.mod(np.arctan2(gy,gx), np.pi) * (9 / np.pi)).astype(int).clip(0,8)
    for row in range(0,96,24):
        for col in range(0,96,24):
            region = np.s_[row:row+24,col:col+24]
            hist = np.bincount(direction[region].ravel(), weights=magnitude[region].ravel(), minlength=9)
            parts.append(hist / (np.linalg.norm(hist) + 1e-6))
    return np.concatenate(parts).astype(np.float32)


@lru_cache(maxsize=2)
def load(path):
    return joblib.load(path)


def evaluate(path, data):
    sample,w,h = pixels(data)
    result = dict(width=w,height=h,state="view",title="Railhead close-up needed",
                  action="Use a square, monochrome inspection-camera close-up looking down on one rail. The rail should run vertically through the frame.")
    if min(w,h)<64 or not .68 <= w/h <= 1.5 or np.ptp(sample.astype(np.int16),axis=2).mean()>3:
        return result
    models = load(path)
    x = features(sample)[None,:]
    if models["view"].predict_proba(x)[0,1] < models["view_threshold"]:
        return result
    scores = models["classifier"].predict_proba(x)[0]
    idx = int(scores.argmax())
    if scores[idx]<models["score_threshold"]:
        return dict(result,state="uncertain",title="Patterns overlap",
                    action="Ask the inspector to compare this close-up with the site measurements and report.")
    return dict(result,state="estimate",title=LABELS[idx],prediction=CLASSES[idx],
                score=round(float(scores[idx])*100),action=ACTIONS[idx])
