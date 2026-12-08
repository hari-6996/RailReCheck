"""Stable presentation-only station groups for inspection records without GPS."""
from dataclasses import dataclass

from flask import abort, request

from . import finding_locations


@dataclass(frozen=True)
class Station:
    code: str
    name: str


STATIONS = {s.code: s for s in (
    Station("ABS", "Abohar"),
    Station("ASR", "Amritsar Junction"),
    Station("BTI", "Bathinda Junction"),
    Station("FZR", "Firozpur Cantonment"),
    Station("JUC", "Jalandhar City"),
    Station("LDH", "Ludhiana Junction"),
    Station("PTK", "Pathankot"),
    Station("PTA", "Patiala"),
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


def register(app):
    finding_locations.register(app)
    app.jinja_env.globals.update(punjab_stations=STATIONS, demo_station=station_for)
