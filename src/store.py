import sqlite3
from flask import abort, current_app, g

METRES_PER_MILE = 1609.344
STATUSES = ("Assigned", "Follow-up needed", "Reviewed")
KINDS = {"XLEVEL": "Crosslevel", "SURFACE": "Surface", "DIP": "Dip"}


def db():
    if "connection" not in g:
        connection = sqlite3.connect(
            current_app.config["DATABASE"].as_uri() + "?mode=rw", uri=True, timeout=15
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        g.connection = connection
    return g.connection


def close(_error=None):
    if "connection" in g:
        g.pop("connection").close()


def one(sql, args=()):
    return db().execute(sql, args).fetchone()


def rows(sql, args=()):
    return db().execute(sql, args).fetchall()


def record(key):
    return one("SELECT * FROM inspections WHERE id=?", (key,)) or abort(404)


def nearby(r, historical=False):
    metres = 25 if historical else 500
    delta = metres / METRES_PER_MILE
    common = [r["mile"], r["line"], r["track"], r["mile"] - delta, r["mile"] + delta]
    sql = """SELECT i.*, abs(i.mile-?)*1609.344 AS distance, t.visit, t.status
             FROM inspections i LEFT JOIN tasks t ON t.record=i.id
             WHERE i.line=? AND i.track=? AND i.mile BETWEEN ? AND ?"""
    if historical:
        sql += (
            " AND i.inspected<? AND i.kind=? ORDER BY i.inspected DESC, distance, i.id"
        )
        common.extend([r["inspected"], r["kind"]])
    else:
        sql += " AND i.inspected=? ORDER BY distance,i.id"
        common.append(r["inspected"])
    return rows(sql, common)


def repeat_condition():
    return """h.line=i.line AND h.track=i.track AND h.kind=i.kind AND h.inspected<i.inspected
              AND h.mile BETWEEN i.mile-25.0/1609.344 AND i.mile+25.0/1609.344"""


def repeat_queue(limit=5):
    return rows(
        f"""SELECT i.id, i.kind, i.inspected, i.line, i.track, i.mile,
                    (SELECT count(*) FROM inspections h WHERE {repeat_condition()}) AS matches
                    FROM inspections i WHERE i.priority='RED'
                    AND NOT EXISTS(SELECT 1 FROM tasks t WHERE t.record=i.id)
                    AND EXISTS(SELECT 1 FROM inspections h WHERE {repeat_condition()})
                    ORDER BY i.inspected DESC, i.id LIMIT ?""",
        (limit,),
    )


def engineer_roster():
    """One open visit counts once, regardless of how many findings it contains."""
    return rows("""
        WITH workload AS (
            SELECT v.id, trim(v.inspector) COLLATE NOCASE AS engineer,
                   EXISTS(SELECT 1 FROM tasks t WHERE t.visit=v.id AND t.status!='Reviewed') AS is_open
            FROM visits v
        )
        SELECT e.id,e.name,coalesce(sum(w.is_open),0) AS open_visits,
               coalesce(max(w.id),0) AS last_visit
        FROM engineers e LEFT JOIN workload w ON e.name=w.engineer
        GROUP BY e.id ORDER BY open_visits,last_visit,e.id
    """)
