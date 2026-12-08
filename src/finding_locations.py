"""Store field coordinates supplied by a reviewer separately from archive measurements."""
from contextlib import closing
from math import isfinite
import sqlite3

from flask import abort, flash, g, redirect, request, url_for

from .store import db, one, record


def field_location(key):
    cache = g.setdefault("field_coordinates", {})
    if key not in cache:
        row = one("SELECT * FROM finding_coordinates WHERE record_id=?", (key,))
        cache[key] = dict(row) if row else None
    return cache[key]


def register(app):
    with closing(sqlite3.connect(app.config["DATABASE"])) as connection, connection:
        connection.execute("""CREATE TABLE IF NOT EXISTS finding_coordinates (
            record_id INTEGER PRIMARY KEY REFERENCES inspections(id),
            lat REAL NOT NULL CHECK(lat BETWEEN -90 AND 90),
            lng REAL NOT NULL CHECK(lng BETWEEN -180 AND 180),
            source TEXT NOT NULL,
            version INTEGER NOT NULL DEFAULT 1
        )""")
    app.jinja_env.globals["field_location"] = field_location

    @app.post("/records/<int:key>/field-location")
    def save_field_location(key):
        record(key)
        if one("SELECT 1 FROM photo_findings WHERE record_id=? AND archive_example=1", (key,)):
            abort(400, "An archive photo example has no field coordinates.")
        try:
            lat = float(request.form["lat"])
            lng = float(request.form["lng"])
            version = int(request.form["version"])
        except (KeyError, ValueError, OverflowError):
            abort(400, "Enter decimal latitude and longitude and reload the form if needed.")
        if not (isfinite(lat) and -90 <= lat <= 90 and isfinite(lng) and -180 <= lng <= 180):
            abort(400, "Use latitude between −90 and 90 and longitude between −180 and 180.")
        source = request.form.get("source", "").strip()
        if not 1 <= len(source) <= 140 or version < 0:
            abort(400, "Enter the field note or report that identifies this finding’s location.")
        with db():
            if version == 0:
                change = db().execute(
                    "INSERT INTO finding_coordinates(record_id,lat,lng,source) VALUES(?,?,?,?) "
                    "ON CONFLICT(record_id) DO NOTHING", (key, lat, lng, source))
            else:
                change = db().execute(
                    "UPDATE finding_coordinates SET lat=?,lng=?,source=?,version=version+1 "
                    "WHERE record_id=? AND version=?", (lat, lng, source, key, version))
            if change.rowcount != 1:
                abort(409, "This location was updated elsewhere. Reload before editing it.")
        flash("Field coordinates saved for finding " + str(key) + ".")
        return redirect(url_for("plan", key=key, _anchor="field-coordinates"), 303)
