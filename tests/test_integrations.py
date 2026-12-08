import base64
import hashlib
import io
import json
import shutil
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from src import google_calendar
from src.calendar_views import CALLBACK, IST
from src.web import ROOT, create_app


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.database = Path(temp.name) / "case.sqlite"
        shutil.copyfile(ROOT / "data/railrecheck.sqlite", self.database)
        self.app = create_app({
            "TESTING": True, "DATABASE": self.database, "SECRET_KEY": "test-secret",
            "RAILRECHECK_API_KEY": "test-key", "GOOGLE_CLIENT_ID": "test-client",
            "GOOGLE_CLIENT_SECRET": "test-google-secret",
            "GOOGLE_CALENDAR_REDIRECT_URI": "http://127.0.0.1:5050" + CALLBACK,
        })
        self.client = self.app.test_client()
        self.headers = {"Authorization": "Bearer test-key"}
        self.api = "/api/inspections/photo"
        with sqlite3.connect(self.database) as conn:
            self.visit = conn.execute("INSERT INTO visits(inspector) VALUES ('Test engineer')").lastrowid
            conn.execute("DELETE FROM tasks WHERE record IN (3,4)")
            conn.execute("INSERT INTO tasks(record,visit,status) VALUES(3,?,'Follow-up needed')", (self.visit,))
            conn.execute("INSERT INTO tasks(record,visit) VALUES(4,?)", (self.visit,))
            conn.execute("INSERT INTO visit_locations VALUES(?,4,'North gate')", (self.visit,))
        self.visit_url = f"/visits/{self.visit}"
        self.schedule = self.visit_url + "/records/3/calendar"
        self.client.get(self.visit_url)
        with self.client.session_transaction() as sess:
            self.csrf = sess["token"]
        self.starts = (datetime.now(IST) + timedelta(days=2)).strftime("%Y-%m-%dT10:30")

    def begin(self):
        res = self.client.post(self.schedule, data=dict(token=self.csrf, starts=self.starts))
        self.assertEqual(res.status_code, 303)
        loc = urlsplit(res.location)
        self.assertEqual(loc.netloc, "accounts.google.com")
        return {k: v[0] for k, v in parse_qs(loc.query).items()}

    def finish(self, state, **kwargs):
        return self.client.get(CALLBACK, query_string={"state": state, **kwargs})

    def test_photo_real_models_and_no_storage(self):
        with sqlite3.connect(self.database) as conn:
            before = conn.execute("SELECT count(*) FROM checks").fetchone()
        for sample, grade in [(204, 5), (133, None)]:
            raw = self.client.get(f"/pictures/{sample}").data
            response = self.client.post(self.api, headers=self.headers,
                                        data={"image": (io.BytesIO(raw), "field.jpg")})
            self.assertEqual(response.status_code, 200, response.data[:180])
            data = response.json
            self.assertEqual(data["surface"]["grade"], grade)
            self.assertIn(data["alignment"]["state"], ("flagged", "unflagged", "inconclusive"))
            self.assertNotIn("preview", data["surface"])
            self.assertGreater(data["image"]["width"], 0)
            for number, item in enumerate(data["boxes"], 1):
                self.assertEqual(item["area"], number)
                self.assertTrue(0 <= item["confidence"] <= 1)
                for v in item["box"].values():
                    self.assertTrue(0 <= v <= 1)
        with sqlite3.connect(self.database) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM checks").fetchone(), before)

    def test_key_and_file_validation(self):
        self.app.config["RAILRECHECK_API_KEY"] = ""
        self.assertEqual(self.client.post(self.api).status_code, 503)
        self.app.config["RAILRECHECK_API_KEY"] = "test-key"
        self.assertEqual(self.client.post(self.api).status_code, 401)
        self.assertEqual(self.client.post(self.api, headers=self.headers, json={}).status_code, 415)
        for raw, code in [(b"bad", 400), (b"x" * (9*1024*1024+1), 413), (b"x"*(10*1024*1024), 413)]:
            response = self.client.post(self.api, headers=self.headers,
                                        data={"image": (io.BytesIO(raw), "photo.jpg")})
            try:
                self.assertEqual(response.status_code, code)
                self.assertIn("error", response.json)
            finally:
                response.request.environ["wsgi.input"].close()
                response.close()
        self.assertEqual(self.client.post("/checks/photo", headers=self.headers).status_code, 400)

    def test_schedule_ui_and_validation(self):
        self.assertIn(self.schedule.encode(), self.client.get(self.visit_url).data)
        self.assertEqual(self.client.get(self.schedule.replace("records/3", "records/4")).status_code, 409)
        self.assertEqual(self.client.get(self.schedule.replace("records/3", "records/99999")).status_code, 404)
        self.assertIn(b"North gate", self.client.get(self.schedule).data)
        self.assertEqual(self.client.post(self.schedule, data={"starts": self.starts}).status_code, 400)
        for value in ("", "2020-01-01T11:00", "2028-02-30T10:30"):
            r = self.client.post(self.schedule, data={"token": self.csrf, "starts": value})
            self.assertEqual(r.status_code, 400)
        self.app.config["GOOGLE_CLIENT_ID"] = ""
        self.assertIn(b"server settings", self.client.get(self.schedule).data)
        self.assertEqual(self.client.post(self.schedule, data={"token": self.csrf, "starts": self.starts}).status_code, 503)

    def test_oauth_creates_correct_event_and_retry_finds_existing(self):
        stored = {}
        def google_response(req):
            if req.full_url == google_calendar.TOKEN:
                grant = {k: v[0] for k, v in parse_qs(req.data.decode()).items()}
                self.assertEqual(grant["code"], "temporary-code")
                self.assertEqual(grant["redirect_uri"], self.app.config["GOOGLE_CALENDAR_REDIRECT_URI"])
                digest = hashlib.sha256(grant["code_verifier"].encode()).digest()
                self.assertEqual(base64.urlsafe_b64encode(digest).decode().rstrip("="), auth["code_challenge"])
                return {"access_token": "temporary-token"}
            self.assertEqual(req.get_header("Authorization"), "Bearer temporary-token")
            if req.get_method() == "GET":
                return stored[req.full_url.rsplit("/", 1)[1]]
            self.assertEqual(req.full_url, google_calendar.EVENTS + "?sendUpdates=none")
            event = json.loads(req.data)
            if event["id"] in stored:
                raise HTTPError(req.full_url, 409, "exists", {}, None)
            stored[event["id"]] = event
            return event

        with patch.object(google_calendar, "exchange", side_effect=google_response):
            for _ in range(2):
                auth = self.begin()
                self.assertEqual(auth["scope"], google_calendar.SCOPE)
                self.assertEqual(auth["code_challenge_method"], "S256")
                response = self.finish(auth["state"], code="temporary-code")
                self.assertIn(self.visit_url + "#calendar-3", response.location)
                self.assertIn(b"Google Calendar confirmed", self.client.get(response.location).data)
                self.assertEqual(self.finish(auth["state"], code="temporary-code").status_code, 400)
        self.assertEqual(len(stored), 1)
        event = next(iter(stored.values()))
        self.assertIn("Record 3", event["summary"])
        self.assertIn("North gate", event["location"])
        self.assertIn("track 1", event["location"])
        self.assertEqual(event["start"]["dateTime"], self.starts + ":00+05:30")
        self.assertEqual(event["end"]["timeZone"], "Asia/Kolkata")
        self.assertEqual(datetime.fromisoformat(event["end"]["dateTime"]) - datetime.fromisoformat(event["start"]["dateTime"]),
                         timedelta(minutes=30))
        self.assertEqual(event["reminders"]["overrides"], [{"method": "popup", "minutes": 30}])
        self.assertNotIn("attendees", event)

    def test_cancel_stale_state_and_foreign_browser(self):
        state = self.begin()["state"]
        foreign = self.app.test_client()
        with patch.object(google_calendar, "add_event") as create:
            self.assertEqual(foreign.get(CALLBACK, query_string={"state": state, "code": "x"}).status_code, 400)
            self.assertEqual(self.finish("invalid", code="x").status_code, 400)
            self.assertEqual(urlsplit(self.finish(state, error="access_denied").location).path, self.schedule)
            self.assertEqual(self.finish(state, code="x").status_code, 400)
            state = self.begin()["state"]
            with sqlite3.connect(self.database) as conn:
                conn.execute("UPDATE calendar_intents SET expires=0")
            self.assertEqual(self.finish(state, code="x").status_code, 400)
            state = self.begin()["state"]
            with sqlite3.connect(self.database) as conn:
                conn.execute("UPDATE tasks SET status='Reviewed' WHERE record=3")
            self.assertEqual(self.finish(state, code="x").status_code, 409)
            create.assert_not_called()

    def test_calendar_error_allows_retry(self):
        state = self.begin()["state"]
        with patch.object(google_calendar, "exchange",
                          side_effect=HTTPError(google_calendar.TOKEN, 400, "denied", {}, None)):
            response = self.finish(state, code="expired-code")
        self.assertEqual(urlsplit(response.location).path, self.schedule)
        self.assertEqual(parse_qs(urlsplit(response.location).query)["starts"], [self.starts])
        self.assertIn(b"Start scheduling again", self.client.get(response.location).data)
        self.assertNotEqual(self.begin()["state"], state)
