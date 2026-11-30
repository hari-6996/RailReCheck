"""Rebuild a fresh project database and priority model from the original archives."""

import argparse
import hashlib
import io
import json
import shutil
import sqlite3
import tempfile
from contextlib import closing
from collections import Counter
from pathlib import Path
from zipfile import ZipFile

import joblib
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import classification_report, confusion_matrix, f1_score
from sklearn.model_selection import GroupShuffleSplit
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder

ROOT = Path(__file__).resolve().parents[1]
FIELDS = ["defect_type", "track_class", "amplitude", "length_ft"]


def build(inspections_zip, photo_zip, destination):
    if destination.exists():
        raise SystemExit("Please choose a new empty output path for the build.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        dir=destination.parent, prefix="rail-build-"
    ) as staging:
        ready = Path(staging) / "ready"
        ready.mkdir()
        (ready / "data").mkdir()
        (ready / "models").mkdir()
        with closing(sqlite3.connect(ready / "data/railrecheck.sqlite")) as db:
            populate(inspections_zip, photo_zip, ready, db)
        ready.rename(destination)


def populate(inspections_zip, photo_zip, destination, db):
    db.executescript((ROOT / "data/schema.sql").read_text())
    db.executescript((ROOT / "data/visit_locations.sql").read_text())
    with ZipFile(inspections_zip) as z:
        name = next(
            n
            for n in z.namelist()
            if not n.startswith("__MACOSX")
            and "Training dataset" in n
            and n.endswith(".xlsx")
        )
        frame = pd.read_excel(io.BytesIO(z.read(name)), sheet_name="Training dataset")
    d = frame[frame.DEF_PRTY.isin(["YEL", "RED"])].copy().reset_index(drop=True)
    for i, row in enumerate(d.itertuples(), 1):
        db.execute(
            "INSERT INTO inspections VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                i,
                int(row.LINE_SEG_NBR),
                int(row.TRACK_SDTK_NBR),
                float(row.MILEPOST),
                pd.Timestamp(row.TEST_DT).date().isoformat(),
                str(row.DEF_NBR),
                row.DFCT_TYPE,
                int(row.CLASS),
                float(row.DEF_AMPLTD),
                float(row.DEF_LGTH),
                row.DEF_PRTY,
            ),
        )
    x = d.rename(
        columns=dict(
            DFCT_TYPE="defect_type",
            CLASS="track_class",
            DEF_AMPLTD="amplitude",
            DEF_LGTH="length_ft",
        )
    )[FIELDS].copy()
    for c in FIELDS[1:]:
        x[c] = pd.to_numeric(x[c])
    y = d.DEF_PRTY
    groups = d.LINE_SEG_NBR.astype(str) + "/" + d.TRACK_SDTK_NBR.astype(str)
    train, test = next(
        GroupShuffleSplit(n_splits=1, test_size=0.25, random_state=42).split(
            x, y, groups
        )
    )
    model = make_pipeline(
        ColumnTransformer(
            [
                ("category", OneHotEncoder(handle_unknown="ignore"), FIELDS[:2]),
                ("measurement", "passthrough", FIELDS[2:]),
            ]
        ),
        RandomForestClassifier(
            n_estimators=100, min_samples_leaf=2, random_state=42, n_jobs=1
        ),
    )
    model.fit(x.iloc[train], y.iloc[train])
    pred = model.predict(x.iloc[test])
    baseline = DummyClassifier(strategy="most_frequent").fit(
        x.iloc[train], y.iloc[train]
    )
    metrics = dict(
        train=len(train),
        test=len(test),
        groups=sorted(groups.iloc[test].unique()),
        baseline_macro_f1=f1_score(
            y.iloc[test], baseline.predict(x.iloc[test]), average="macro"
        ),
        report=classification_report(y.iloc[test], pred, output_dict=True),
        confusion_labels=["RED", "YEL"],
        confusion_matrix=confusion_matrix(
            y.iloc[test], pred, labels=["RED", "YEL"]
        ).tolist(),
    )
    joblib.dump(model, destination / "models/priority.joblib", compress=3)
    (destination / "models/priority_metrics.json").write_text(
        json.dumps(metrics, indent=2)
    )
    bank = destination / "data/photos.zip"
    with ZipFile(photo_zip) as outer:
        nested = [
            n
            for n in outer.namelist()
            if n.endswith(".zip") and not n.startswith("__MACOSX")
        ]
        if nested:
            with outer.open(nested[0]) as a, bank.open("wb") as b:
                shutil.copyfileobj(a, b)
        else:
            shutil.copyfile(photo_zip, bank)
    totals = Counter()
    seen = set()
    with ZipFile(bank) as z:
        members = set(z.namelist())
        for split in ["test", "valid", "train"]:
            for name in sorted(
                n
                for n in members
                if f"/{split}/images/" in n and n.lower().endswith(".jpg")
            ):
                label = name.replace("/images/", "/labels/").rsplit(".", 1)[0] + ".txt"
                if label not in members:
                    continue
                digest = hashlib.sha256(z.read(name)).hexdigest()
                if digest in seen:
                    continue
                rows = []
                for s in z.read(label).decode("utf-8-sig").splitlines():
                    if not s.strip():
                        continue
                    cls, cx, cy, w, h = s.split()
                    box = (int(cls), float(cx), float(cy), float(w), float(h))
                    if not (
                        0 <= box[0] < 10
                        and all(0 <= v <= 1 for v in box[1:])
                        and min(box[3:]) > 0
                    ):
                        raise ValueError(f"Invalid annotation in {label}")
                    rows.append(box)
                seen.add(digest)
                key = db.execute(
                    "INSERT INTO photos(member,split,box_count,classes,file_hash) VALUES (?,?,?,?,?)",
                    (
                        name,
                        split,
                        len(rows),
                        ",".join(str(i) for i in sorted({r[0] for r in rows})),
                        digest,
                    ),
                ).lastrowid
                db.executemany(
                    "INSERT INTO annotations VALUES (?,?,?,?,?,?)",
                    [(key, *r) for r in rows],
                )
                totals[split] += 1
    db.commit()
    print("Inspection records:", len(d), "Matched photos:", dict(totals))
    print("Database:", db.execute("PRAGMA integrity_check").fetchone()[0])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("workbook_zip", type=Path)
    p.add_argument("photo_zip", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    build(args.workbook_zip, args.photo_zip, args.output)
