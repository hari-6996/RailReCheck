"""Create planner findings from saved photo checks without inventing measurement values."""
import math
import re
import sqlite3
from contextlib import closing
from datetime import date

from flask import abort, flash, redirect, request, url_for

from .scan_summary import box_sizes, no_automatic_flag, review_flag
from .store import db, engineer_roster, one


PHOTO_KINDS = {
    "WEAR": "Visible surface wear",
    "SHIFT": "Possible break or sideways shift",
    "FIXING": "Fastener or joint issue",
    "VISUAL": "Other visible issue",
}
# Internal section identifiers keep user-reported positions apart from archive mileposts.
SECTION_IDS = {"ABS": 101, "ASR": 102, "BTI": 103, "FZR": 104,
               "JUC": 105, "LDH": 106, "PTK": 107, "PTA": 108}


def upgrade(path):
    with closing(sqlite3.connect(path, timeout=30)) as con, con:
        con.execute("PRAGMA legacy_alter_table=ON")
        con.execute("BEGIN IMMEDIATE")
        columns = con.execute("PRAGMA table_info(inspections)").fetchall()
        if any(c[1] in ("amplitude", "feet", "track_class") and c[3] for c in columns):
            # Rebuild only this table. Preserve its original columns, indexes, triggers
            # and inbound references. The entire change rolls back together on failure.
            ddl = con.execute("SELECT sql FROM sqlite_master WHERE name='inspections'").fetchone()[0]
            ddl = re.sub(r'\b(track_class INTEGER|amplitude REAL|feet REAL) NOT NULL', r'\1', ddl, flags=re.I)
            dependents = con.execute("SELECT sql FROM sqlite_master WHERE tbl_name='inspections' "
                                     "AND type IN ('index','trigger') AND sql IS NOT NULL").fetchall()
            con.execute("ALTER TABLE inspections RENAME TO inspections_before_photo_update")
            con.execute(ddl)
            con.execute("INSERT INTO inspections SELECT * FROM inspections_before_photo_update")
            con.execute("DROP TABLE inspections_before_photo_update")
            for (statement,) in dependents:
                con.execute(statement)
            if con.execute("PRAGMA foreign_key_check").fetchone():
                raise RuntimeError("Could not preserve database references during upgrade.")
        con.execute("""CREATE TABLE IF NOT EXISTS photo_findings (
            check_id INTEGER PRIMARY KEY REFERENCES checks(id),
            record_id INTEGER NOT NULL UNIQUE REFERENCES inspections(id),
            station TEXT NOT NULL, location_note TEXT NOT NULL, notes TEXT NOT NULL,
            archive_example INTEGER NOT NULL CHECK(archive_example IN (0,1))
        )""")


def photo_finding(record_id):
    return one("SELECT f.*,c.source_photo AS photo_id FROM photo_findings f JOIN checks c ON c.id=f.check_id WHERE f.record_id=?", (record_id,))


def finding_for_check(check_id):
    return one("SELECT record_id FROM photo_findings WHERE check_id=?", (check_id,))


def register(app):
    upgrade(app.config["DATABASE"])
    app.jinja_env.globals.update(photo_kinds=PHOTO_KINDS, photo_finding=photo_finding,
                                 finding_for_check=finding_for_check, review_flag=review_flag,
                                 box_sizes=box_sizes, no_automatic_flag=no_automatic_flag, scan_engineers=engineer_roster)

    @app.post("/checks/<int:key>/finding")
    def add_photo_finding(key):
        check = one("SELECT kind,source_photo,length(image) AS size FROM checks WHERE id=?", (key,))
        if not check or check["kind"] != "photo" or not (check["source_photo"] or check["size"]):
            abort(400, "Scan a photo first.")
        form = request.form
        station = form.get("station", "")
        kind, priority = form.get("finding_type"), form.get("priority")
        track, km = form.get("track", type=int), form.get("km", type=float)
        place, notes = (form.get(k, "").strip() for k in ("location_note", "notes"))
        if station not in SECTION_IDS or kind not in PHOTO_KINDS or priority not in ("RED", "YEL"):
            abort(400, "Choose a station, finding type and review priority.")
        if track is None or not 0 <= track <= 999 or km is None or not math.isfinite(km) or not 0 <= km <= 100000:
            abort(400, "Enter the track number and the recorded kilometre marker.")
        if len(place) > 140 or len(notes) > 1200:
            abort(400, "Shorten the landmark or inspection note.")
        coords = None
        sample = check["source_photo"] is not None
        if any(form.get(k, "").strip() for k in ("lat","lng","coordinate_source")):
            lat, lng = form.get("lat", type=float), form.get("lng", type=float)
            source = form.get("coordinate_source", "").strip()
            if sample or lat is None or lng is None or not -90 <= lat <= 90 or not -180 <= lng <= 180 or not 1 <= len(source) <= 140:
                abort(400, "Use both coordinates and their source for a field photo.")
            coords = lat, lng, source
        with db():
            db().execute("BEGIN IMMEDIATE")
            existing = finding_for_check(key) or one("SELECT record AS record_id FROM evidence WHERE check_id=?", (key,))
            if existing:
                return redirect(url_for("plan", key=existing["record_id"]), 303)
            engineer = None
            if form.get("engineer_id", ""):
                engineer = one("SELECT id,name FROM engineers WHERE id=?", (form.get("engineer_id",type=int),))
                if engineer is None:
                    abort(400, "Select an engineer from the roster.")
            line = SECTION_IDS[station] + (100 if sample else 0)
            rid = db().execute("""INSERT INTO inspections
                (line,track,mile,inspected,source_defect,kind,priority)
                VALUES (?,?,?,?,?,?,?)""", (line, track, km / 1.609344, date.today().isoformat(),
                                             "Photo inspection", kind, priority)).lastrowid
            db().execute("INSERT INTO photo_findings VALUES(?,?,?,?,?,?)",
                         (key,rid,station,place,notes,int(sample)))
            if coords:
                db().execute("INSERT INTO finding_coordinates(record_id,lat,lng,source) VALUES(?,?,?,?)",
                             (rid,*coords))
            if engineer:
                visit = db().execute("INSERT INTO visits(inspector) VALUES (?)", (engineer["name"],)).lastrowid
                db().execute("INSERT INTO tasks(record,visit) VALUES (?,?)", (rid,visit))
                db().execute("INSERT INTO visit_locations(visit,anchor_record,landmark) VALUES(?,?,?)",
                             (visit,rid,place or station))
        if engineer:
            flash(f"Finding {rid} assigned to {engineer['name']}.")
            return redirect(url_for("visit", key=visit), 303)
        flash(f"Finding {rid} saved to Plan a visit.")
        return redirect(url_for("plan", key=rid), 303)
