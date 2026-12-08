"""Stable presentation-only station groups for inspection records without GPS."""
from dataclasses import dataclass

from flask import abort, request

from . import finding_locations, photo_findings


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


FIELD_STATIONS = {line + offset: STATIONS[code] for code, line in photo_findings.SECTION_IDS.items()
                  for offset in (0, 100)}


def corridor(line):
    if line in FIELD_STATIONS:
        return FIELD_STATIONS[line].name + " station area"
    if line not in BANDS:
        return f"Line {line}"
    _, first, second = BANDS[line]
    return f"{STATIONS[first].name} – {STATIONS[second].name} demo section"


def station_for(line, mile):
    if line in FIELD_STATIONS:
        return FIELD_STATIONS[line]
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
            field = photo_findings.SECTION_IDS[code]
            return f"((i.line=? AND i.mile {comparison} ?) OR i.line IN (?,?))", [line, cut, field, field + 100]
    abort(400, "Choose one of the Punjab demo stations.")


def register(app):
    finding_locations.register(app)
    photo_findings.register(app)
    app.jinja_env.globals.update(punjab_stations=STATIONS, demo_station=station_for,
                                is_photo_section=FIELD_STATIONS.__contains__)
