"""Google OAuth and Calendar transport. Tokens live only for the current request."""
import base64
import hashlib
import json
from datetime import datetime
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
EVENTS = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
SCOPE = "https://www.googleapis.com/auth/calendar.events.owned"


class CalendarError(Exception):
    pass


def authorization_url(config, state, verifier):
    challenge = hashlib.sha256(verifier.encode("ascii")).digest()
    return AUTHORIZE + "?" + urlencode({
        "client_id": config["GOOGLE_CLIENT_ID"],
        "redirect_uri": config["GOOGLE_CALENDAR_REDIRECT_URI"],
        "response_type": "code", "scope": SCOPE, "state": state,
        "access_type": "online", "prompt": "select_account",
        "code_challenge_method": "S256",
        "code_challenge": base64.urlsafe_b64encode(challenge).rstrip(b"=").decode("ascii"),
    })


def exchange(req):
    try:
        with urlopen(req, timeout=15) as response:
            payload = json.load(response)
            if not isinstance(payload, dict):
                raise ValueError("Unexpected response from Google")
            return payload
    except HTTPError:
        raise
    except (URLError, OSError, ValueError) as exc:
        raise CalendarError("Google could not confirm the request. Try the same date and time again.") from exc


def add_event(config, code, verifier, event):
    grant = urlencode({
        "client_id": config["GOOGLE_CLIENT_ID"], "client_secret": config["GOOGLE_CLIENT_SECRET"],
        "code": code, "code_verifier": verifier, "grant_type": "authorization_code",
        "redirect_uri": config["GOOGLE_CALENDAR_REDIRECT_URI"],
    }).encode()
    try:
        credentials = exchange(Request(TOKEN, data=grant))
    except HTTPError as exc:
        raise CalendarError("Google sign-in could not finish. Start scheduling again.") from exc
    token = credentials.get("access_token")
    if not token:
        raise CalendarError("Google did not grant calendar access. Start scheduling again.")
    headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
    try:
        answer = exchange(Request(EVENTS + "?sendUpdates=none", data=json.dumps(event).encode(),
                                  headers=headers, method="POST"))
    except HTTPError as exc:
        if exc.code != 409:
            raise CalendarError("Google could not save the event. Check calendar access and retry the same time.") from exc
        # Google may have accepted a previous insert before a network timeout.
        try:
            answer = exchange(Request(EVENTS + "/" + event["id"], headers=headers))
        except HTTPError as check:
            raise CalendarError("Google could not verify the existing event. Check your calendar.") from check
    if (answer.get("id") != event["id"] or answer.get("status") == "cancelled"
            or answer.get("extendedProperties", {}).get("private", {}).get("railrecheck") != event["id"]):
        raise CalendarError("The event could not be confirmed. Check the selected Google Calendar.")
    try:
        actual = datetime.fromisoformat(answer["start"]["dateTime"])
    except (KeyError, TypeError, ValueError) as exc:
        raise CalendarError("Check the date of the existing event in Google Calendar.") from exc
    if actual != datetime.fromisoformat(event["start"]["dateTime"]):
        raise CalendarError("This event was moved in Google Calendar. Check its current time there.")
