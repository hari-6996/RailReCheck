import hashlib
import hmac
import secrets
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from flask import (Blueprint, abort, current_app, flash, redirect, render_template,
                   request, session, url_for)

from . import google_calendar as google
from .store import KINDS, db, one

calendar = Blueprint("calendar", __name__)
IST = timezone(timedelta(hours=5, minutes=30))
CALLBACK = "/integrations/google/calendar/callback"


def configured():
    config = current_app.config
    uri = urlsplit(config["GOOGLE_CALENDAR_REDIRECT_URI"] or "")
    local = uri.scheme == "http" and uri.hostname in {"localhost", "127.0.0.1"}
    return bool(config["GOOGLE_CLIENT_ID"] and config["GOOGLE_CLIENT_SECRET"]
                and uri.hostname and (uri.scheme == "https" or local) and uri.path == CALLBACK
                and not (uri.username or uri.password or uri.query or uri.fragment))


def finding(key, rid):
    return one("""SELECT t.status, i.kind, i.line, i.track, i.mile, l.landmark
                  FROM tasks t JOIN inspections i ON i.id=t.record
                  LEFT JOIN visit_locations l ON l.visit=t.visit
                  WHERE t.visit=? AND t.record=?""", (key, rid)) or abort(404)


def location(row):
    marker = current_app.jinja_env.filters["km"](row["mile"])
    track = f"Line {row['line']}, track {row['track']}, km {marker}"
    return f"{row['landmark']} · {track}" if row["landmark"] else track


def browser_id():
    return hashlib.sha256(session["token"].encode()).hexdigest()


def make_event(key, rid, row, starts):
    identity = f"calendar-v1/{key}/{rid}/{starts.isoformat()}".encode()
    secret = current_app.secret_key
    secret = secret.encode() if isinstance(secret, str) else secret
    event_id = hmac.new(secret, identity, hashlib.sha256).hexdigest()
    return {
        "id": event_id, "summary": f"RailReCheck follow-up · Record {rid}",
        "description": f"Visit {key} · Record {rid} · {KINDS[row['kind']]} finding",
        "location": location(row),
        "start": {"dateTime": starts.isoformat(), "timeZone": "Asia/Kolkata"},
        "end": {"dateTime": (starts + timedelta(minutes=30)).isoformat(), "timeZone": "Asia/Kolkata"},
        "reminders": {"useDefault": False, "overrides": [{"method": "popup", "minutes": 30}]},
        "extendedProperties": {"private": {"railrecheck": event_id}},
    }


@calendar.after_request
def private(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@calendar.route("/visits/<int:key>/records/<int:rid>/calendar", methods=["GET", "POST"])
def schedule(key, rid):
    row = finding(key, rid)
    ready = configured()
    now = datetime.now(IST)
    value = (request.form if request.method == "POST" else request.args).get("starts", "")[:32]

    def page(message=None, status=200):
        return render_template("calendar_followup.html", nav="visits", key=key, rid=rid,
                               place=location(row), ready=ready, message=message, value=value,
                               earliest=now.strftime("%Y-%m-%dT%H:%M")), status

    if row["status"] != "Follow-up needed":
        abort(409, "This record must be marked Follow-up needed before scheduling.")
    if request.method == "GET":
        return page()
    if not ready:
        return page("Google Calendar setup is incomplete.", 503)
    try:
        starts = datetime.strptime(value, "%Y-%m-%dT%H:%M").replace(tzinfo=IST)
        if starts <= now or starts.year >= 9999:
            raise ValueError
    except ValueError:
        return page("Choose a future date and time in India Standard Time.", 400)
    nonce, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    timestamp = int(time.time())
    with db():
        db().execute("DELETE FROM calendar_intents WHERE expires <= ?", (timestamp,))
        db().execute("INSERT INTO calendar_intents VALUES (?,?,?,?,?,?,?)",
                     (nonce, browser_id(), verifier, key, rid, starts.isoformat(), timestamp + 600))
    return redirect(google.authorization_url(current_app.config, nonce, verifier), 303)


@calendar.get(CALLBACK)
def callback():
    state = request.args.get("state", "")
    with db():
        intent = db().execute(
            "DELETE FROM calendar_intents WHERE state=? AND browser=? AND expires>? RETURNING *",
            (state, browser_id(), int(time.time())),
        ).fetchone()
    if intent is None:
        abort(400, "This scheduling link expired or was already used. Open the finding and start again.")
    key, rid = intent["visit"], intent["finding"]
    starts = datetime.fromisoformat(intent["starts"])
    back = url_for("calendar.schedule", key=key, rid=rid, starts=starts.strftime("%Y-%m-%dT%H:%M"))
    if request.args.get("error") or not request.args.get("code"):
        flash("Calendar scheduling cancelled. No event was added.")
        return redirect(back, 303)
    row = finding(key, rid)
    if row["status"] != "Follow-up needed" or starts <= datetime.now(IST):
        abort(409, "The finding or scheduled time changed. Review the finding before scheduling again.")
    if not configured():
        flash("Calendar setup changed. Reconnect Google Calendar to schedule this follow-up.")
        return redirect(back, 303)
    try:
        google.add_event(current_app.config, request.args["code"], intent["verifier"],
                         make_event(key, rid, row, starts))
    except google.CalendarError as exc:
        flash(str(exc))
        return redirect(back, 303)
    flash(f"Google Calendar confirmed the follow-up for record {rid} on {starts:%d %b %Y at %H:%M} IST.")
    return redirect(url_for("visit", key=key, _anchor=f"calendar-{rid}"), 303)
