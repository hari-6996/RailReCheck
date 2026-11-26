"""Import saved CLI visits into a fresh RailReCheck database, preserving source record IDs."""

import argparse
import csv
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def migrate(folder, destination):
    original = folder / "visits.sqlite"
    cleaned = folder / "inspections_clean.csv"
    if not (original.is_file() and cleaned.is_file() and destination.is_file()):
        raise ValueError(
            "Choose the old outputs folder containing visits.sqlite and inspections_clean.csv, and an existing project database."
        )
    with sqlite3.connect(original.resolve().as_uri() + "?mode=ro", uri=True) as old:
        cols = {r[1] for r in old.execute("PRAGMA table_info(visit_findings)")}
        note = "COALESCE(notes,'')" if "notes" in cols else "''"
        visits = old.execute(
            "SELECT visit_id,inspector,created_at FROM visits"
        ).fetchall()
        findings = old.execute(
            f"SELECT record_id,visit_id,status,{note} FROM visit_findings"
        ).fetchall()
    if not findings:
        return 0, 0
    with sqlite3.connect(destination.resolve().as_uri() + "?mode=rw", uri=True) as db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT count(*) FROM visits").fetchone()[0]:
            raise ValueError(
                "The destination already contains visits. Import into a fresh extracted copy to keep existing reviews."
            )
        keys = {r[0] for r in findings}
        with cleaned.open(encoding="utf-8-sig", newline="") as f:
            for i, r in enumerate(csv.DictReader(f), 1):
                if i not in keys:
                    continue
                actual = db.execute(
                    "SELECT line,track,inspected,mile,kind,priority FROM inspections WHERE id=?",
                    (i,),
                ).fetchone()
                expected = (
                    int(float(r["line_segment"])),
                    int(float(r["track_number"])),
                    r["inspection_date"][:10],
                    float(r["milepost"]),
                    r["defect_type"],
                    r["priority"],
                )
                if (
                    not actual
                    or actual[:3] != expected[:3]
                    or abs(actual[3] - expected[3]) > 1e-6
                    or actual[4:] != expected[4:]
                ):
                    raise ValueError(
                        f"Record {i} does not match the new inspection archive."
                    )
                keys.remove(i)
        if keys:
            raise ValueError("Some assigned records are missing from the old CSV.")
        db.executemany(
            "INSERT INTO visits(id,inspector,created) VALUES (?,?,?)", visits
        )
        db.executemany(
            "INSERT INTO tasks(record,visit,status,note) VALUES (?,?,?,?)", findings
        )
    return len(visits), len(findings)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old_outputs", type=Path)
    parser.add_argument(
        "--database", type=Path, default=ROOT / "data/railrecheck.sqlite"
    )
    args = parser.parse_args()
    try:
        v, f = migrate(args.old_outputs, args.database)
        print(f"Imported {v} visits and {f} assigned findings.")
    except (ValueError, KeyError, OSError, sqlite3.Error) as error:
        raise SystemExit(str(error))
