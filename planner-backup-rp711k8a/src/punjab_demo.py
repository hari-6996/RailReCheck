"""Stable presentation-only station groups for inspection records without GPS."""
from dataclasses import dataclass
from math import cos, radians

from flask import abort, request

from . import finding_locations


@dataclass(frozen=True)
class Station:
    code: str
    name: str
    lat: float
    lng: float


STATIONS = {s.code: s for s in (
    Station("ABS", "Abohar", 30.13938, 74.19569),
    Station("ASR", "Amritsar Junction", 31.63151, 74.85802),
    Station("BTI", "Bathinda Junction", 30.20949, 74.93208),
    Station("FZR", "Firozpur Cantonment", 30.94249, 74.61844),
    Station("JUC", "Jalandhar City", 31.33167, 75.59150),
    Station("LDH", "Ludhiana Junction", 30.91237, 75.84787),
    Station("PTK", "Pathankot", 32.27180, 75.64443),
    Station("PTA", "Patiala", 30.34425, 76.40410),
)}

# Splits fall in gaps wider than the planner's 500 m search radius.
# Line numbers and mileposts are archive identifiers, not Punjab railway identifiers.
BANDS = {
    1: (78, "ASR", "PTK"),
    2: (147, "BTI", "ABS"),
    3: (337, "JUC", "LDH"),
    4: (95.5, "FZR", "PTA"),
}


def corridor(line):
    if line not in BANDS:
        return f"Line {line}"
    _, first, second = BANDS[line]
    return f"{STATIONS[first].name} – {STATIONS[second].name} demo section"


def station_for(line, mile):
    if line not in BANDS or mile is None:
        return None
    cut, low, high = BANDS[line]
    return STATIONS[low if mile < cut else high]


def station_filter():
    code = request.args.get("station", "").upper().strip()
    if not code:
        return "", []
    for line, (cut, low, high) in BANDS.items():
        if code == low or code == high:
            comparison = "<" if code == low else ">="
            return f"i.line=? AND i.mile {comparison} ?", [line, cut]
    abort(400, "Choose one of the Punjab demo stations.")


def point_for(record):
    station = station_for(record["line"], record["mile"])
    if not station:
        return None
    # Fold the archive distance into short parallel strips around the station.
    # Identical line/track/mile positions always get the same demo pin.
    strip, along = divmod(round(record["mile"] * 1609.344), 2400)
    east = (along - 1200) * (-1 if strip % 2 else 1)
    north = ((strip % 15) - 7) * 135 + record["track"] * 8
    side = ("east" if east >= 0 else "west") if abs(east) >= abs(north) else ("north" if north >= 0 else "south")
    return {"lat": round(station.lat + north / 111320, 6),
            "lng": round(station.lng + east / (111320 * cos(radians(station.lat))), 6),
            "name": f"{station.name} · {side} side", "station": station.code}


def displayed_point(record):
    point = point_for(record)
    field = finding_locations.field_location(record["id"])
    if not field or not point:
        return point
    return {**point, "lat": field["lat"], "lng": field["lng"],
            "name": "Field location · Finding " + str(record["id"]), "field": True}


def register(app):
    finding_locations.register(app)
    app.jinja_env.globals["displayed_point"] = displayed_point
    app.jinja_env.globals.update(punjab_stations=STATIONS, demo_station=station_for, demo_point=point_for)
