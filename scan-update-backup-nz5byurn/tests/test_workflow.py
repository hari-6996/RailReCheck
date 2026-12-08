import csv
import concurrent.futures
import io
import json
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from src.store import nearby, record
from src.web import ROOT, create_app


class InspectionWorkflow(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.database = Path(self.temp.name) / "inspection.sqlite"
        shutil.copyfile(ROOT / "data/railrecheck.sqlite", self.database)
        with sqlite3.connect(self.database) as copied:
            copied.execute("PRAGMA foreign_keys=ON")
            copied.executescript((ROOT / "data/visit_locations.sql").read_text())
            for table in ("photo_severity_reports", "photo_readings", "record_references", "visit_locations", "evidence",
                          "reviews", "tasks", "visits", "checks"):
                copied.execute("DELETE FROM " + table)
        self.app = create_app(
            {"TESTING": True, "DATABASE": self.database, "SECRET_KEY": "test"}
        )
        self.client = self.app.test_client()
        self.client.get("/")
        with self.client.session_transaction() as session:
            self.token = session["token"]

    def tearDown(self):
        self.temp.cleanup()

    def post(self, path, **fields):
        return self.client.post(
            path, data={"token": self.token, **fields}, follow_redirects=False
        )

    def test_archive_ground_truth(self):
        with self.app.app_context():
            selected = record(4)
            self.assertEqual([r["id"] for r in nearby(selected)], [4, 3, 5])
            self.assertEqual([r["id"] for r in nearby(selected, True)], [10155, 17495])
        with sqlite3.connect(self.database) as conn:
            self.assertEqual(conn.execute("pragma integrity_check").fetchone(), ("ok",))
            self.assertEqual(conn.execute("pragma foreign_key_check").fetchall(), [])
            for table, count in [
                ("inspections", 23847),
                ("photos", 7587),
                ("annotations", 35549),
            ]:
                self.assertEqual(
                    conn.execute("SELECT count(*) FROM " + table).fetchone()[0], count
                )

    def test_visit_and_report(self):
        go = self.post("/records/4/assign", inspector="Arun").location
        self.assertIn("Visit 1".encode(), self.client.get(go).data)
        self.assertEqual(self.post("/records/3/assign", inspector="Arun").location, go)
        resp = self.post(
            "/visits/1/records/3",
            status="Follow-up needed",
            version="0",
            note="Repeat measurement requested",
        )
        self.assertEqual(resp.status_code, 303)
        self.assertEqual(
            self.post(
                "/visits/1/records/3", status="Reviewed", version="0"
            ).status_code,
            409,
        )
        report = list(
            csv.DictReader(
                io.StringIO(self.client.get("/visits.csv").data.decode("utf-8-sig"))
            )
        )
        self.assertEqual([r["record_id"] for r in report], ["3", "4", "5"])
        self.assertEqual(report[0]["notes"], "Repeat measurement requested")
        self.assertEqual(report[1]["status"], "Assigned")
        for url in ["/visits", "/visits?status=Follow-up+needed", "/records?q=4", go]:
            self.assertEqual(self.client.get(url).status_code, 200)
        new_client = self.app.test_client()
        self.assertIn(b"Repeat measurement requested", new_client.get(go).data)

    def test_simultaneous_field_assignment(self):
        def assign(name):
            client = self.app.test_client()
            client.get("/")
            with client.session_transaction() as sess:
                token = sess["token"]
            return client.post(
                "/records/4/assign", data=dict(inspector=name, token=token)
            ).location

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as threads:
            targets = list(threads.map(assign, ["Arun", "Maya"]))
        self.assertEqual(targets, ["/visits/1", "/visits/1"])
        with sqlite3.connect(self.database) as conn:
            self.assertEqual(
                conn.execute("SELECT count(*) FROM visits").fetchone()[0], 1
            )
            self.assertEqual(
                conn.execute("SELECT count(*) FROM tasks").fetchone()[0], 3
            )

    def test_demo_location_assignment_and_times(self):
        page = self.client.get("/records?line=3&track=1&marker=377.221&q=4").get_data(
            as_text=True
        )
        self.assertIn("1 matching record", page)
        self.assertIn("River section", page)
        self.assertIn("km 377.221", page)
        self.assertIn(
            "No matching locations",
            self.client.get("/records?track=2&q=4").get_data(as_text=True),
        )
        self.assertEqual(self.client.get("/records?marker=nan").status_code, 400)
        details = self.client.get("/records/4").get_data(as_text=True)
        self.assertIn("45.4 m toward lower km", details)
        self.assertIn("214.3 m toward higher km", details)
        self.assertNotIn("2013-01-30", details)
        go = self.post(
            "/records/4/assign", inspector="Arun", landmark="Section office"
        ).location
        self.assertIn("Section office", self.client.get(go).get_data(as_text=True))
        self.post("/visits/1/records/3", status="Reviewed", version="0", note="Checked")
        report = list(
            csv.DictReader(
                io.StringIO(self.client.get("/visits.csv").data.decode("utf-8-sig"))
            )
        )
        self.assertEqual(report[0]["meeting_point"], "Section office")
        self.assertEqual(report[0]["demo_section"], "River section")
        self.assertNotIn("inspection_date", report[0])
        with sqlite3.connect(self.database) as db:
            from src.web import local_time

            self.assertEqual(
                db.execute(
                    "SELECT demo_as_of_utc=CURRENT_TIMESTAMP FROM demo_inspections WHERE id=4"
                ).fetchone()[0],
                1,
            )
            stamp = db.execute("SELECT created FROM visits WHERE id=1").fetchone()[0]
            self.assertEqual(report[0]["assigned_at_local"], local_time(stamp))
            stamp = db.execute("SELECT created FROM reviews WHERE record=3").fetchone()[
                0
            ]
            self.assertEqual(report[0]["last_reviewed_at_local"], local_time(stamp))
            self.assertEqual(report[1]["last_reviewed_at_local"], "")
            self.assertEqual(
                db.execute("SELECT inspected FROM inspections WHERE id=4").fetchone()[
                    0
                ],
                "2013-01-30",
            )

    def test_example_opens_an_available_record(self):
        self.assertEqual(self.client.get("/records/example").location, "/records/4")
        self.post("/records/4/assign", inspector="Arun")
        old = self.client.get("/records/4").get_data(as_text=True)
        self.assertIn("Find an available location", old)
        new = self.client.get("/records/example", follow_redirects=True)
        self.assertIn('value="auto"', new.get_data(as_text=True))
        self.assertNotEqual(new.request.path, "/records/4")
        with sqlite3.connect(self.database) as db:
            db.execute(
                "INSERT OR IGNORE INTO tasks(record,visit) SELECT id,1 FROM inspections"
            )
        self.assertEqual(self.client.get("/records/example").location, "/visits")

    def test_existing_visit_upgrade(self):
        with sqlite3.connect(self.database) as db:
            db.execute("DROP TABLE visit_locations")
            db.execute(
                "INSERT INTO visits(id,inspector) VALUES (70,'Original inspector')"
            )
            db.execute(
                "INSERT INTO tasks(record,visit,note) VALUES (4,70,'Original note')"
            )
        upgraded = create_app(
            {"TESTING": True, "DATABASE": self.database}
        ).test_client()
        self.assertIn(
            "Original note", upgraded.get("/visits/70").get_data(as_text=True)
        )
        report = list(
            csv.DictReader(
                io.StringIO(upgraded.get("/visits.csv").data.decode("utf-8-sig"))
            )
        )
        self.assertEqual(report[0]["meeting_point"], "")
        self.assertEqual(report[0]["inspector"], "Original inspector")

    def test_auto_assignment_uses_preview_and_balances_open_visits(self):
        from src.store import engineer_roster

        with self.app.app_context():
            roster = engineer_roster()
            self.assertEqual(len(roster), 25)
            self.assertTrue(all(len(e["name"].split()) >= 3 for e in roster))
            first, second = roster[:2]
        plan = self.client.get("/records/4").get_data(as_text=True)
        self.assertIn(first["name"], plan)
        self.assertIn("221 metres past the 377 km marker", plan)
        values = dict(
            mode="auto",
            expected_engineer=first["id"],
            expected_count=3,
            landmark="Meeting point A",
        )
        go = self.post("/records/4/assign", **values).location
        self.assertEqual(go, "/visits/1")
        self.assertEqual(self.post("/records/4/assign", **values).location, go)
        page = self.client.get(go).get_data(as_text=True)
        self.assertIn(first["name"], page)
        self.assertIn("Meeting point A", page)
        stale = self.post(
            "/records/1/assign",
            mode="auto",
            expected_engineer=first["id"],
            expected_count=1,
        )
        self.assertIn("/records/1", stale.location)
        with self.app.app_context():
            updated = engineer_roster()
            self.assertEqual(updated[0]["id"], second["id"])
            self.assertEqual(updated[-1]["open_visits"], 1)
        self.post("/records/1/assign", mode="manual", engineer_id=second["id"])
        with sqlite3.connect(self.database) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM visits").fetchone()[0], 2)
            db.execute("UPDATE tasks SET status='Reviewed' WHERE visit=1")
        with self.app.app_context():
            self.assertEqual(
                next(e for e in engineer_roster() if e["id"] == first["id"])[
                    "open_visits"
                ],
                0,
            )

    def test_only_explicitly_reviewed_archive_photos_are_linked(self):
        import html

        self.assertIn(
            b"No verified photo for record 4", self.client.get("/records/4").data
        )
        self.assertIn(b"Record 4", self.client.get("/photos?record=4&q=1").data)
        check = self.client.get("/photos/1/markings?record=4").get_data(as_text=True)
        self.assertIn("Verification basis", check)
        url = "/records/4/reference/1"
        # Synthetic reviewer input exercises storage; it is never part of the distributed database.
        inputs = dict(
            engineer=1, basis="Synthetic verification for the isolated test database."
        )
        self.assertEqual(self.post(url, **inputs).status_code, 400)
        self.assertEqual(
            self.post(url, confirmed="yes", engineer=1, basis="").status_code, 400
        )
        self.assertEqual(self.post(url, confirmed="yes", **inputs).status_code, 303)
        self.post(url, confirmed="yes", **inputs)
        self.assertIn(
            "Synthetic verification",
            self.client.get("/records/4").get_data(as_text=True),
        )
        self.assertNotIn(
            "Synthetic verification",
            self.client.get("/records/3").get_data(as_text=True),
        )
        go = self.post("/records/4/assign", mode="manual", engineer_id=1).location
        self.assertIn("Archive photo 1", self.client.get(go).get_data(as_text=True))
        with sqlite3.connect(self.database) as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM record_references").fetchone()[0], 1
            )
            self.assertEqual(
                db.execute("SELECT count(*) FROM evidence").fetchone()[0], 0
            )
        self.post(url + "/remove")
        self.assertIn(
            b"No verified photo for record 4", self.client.get("/records/4").data
        )

    def test_dashboard_queue(self):
        self.assertIn(b"3,937", self.client.get("/").data)
        self.assertIn(b"3,937", self.client.get("/records?repeat=1&priority=RED").data)
        self.post("/records/4/assign", inspector="Arun")
        self.assertIn(b"3,936", self.client.get("/").data)
        self.assertEqual(self.client.get("/inspect?sample=0").status_code, 404)

    def test_checks_and_evidence(self):
        go = self.post(
            "/checks/measurement", kind="XLEVEL", track_class=5, amplitude=0.9, feet=3
        ).location
        self.assertIn(b"Yellow", self.client.get(go).data)
        for params in [
            dict(kind="DIP", track_class=5, amplitude="nan", feet=3),
            dict(kind="unknown", track_class=5, amplitude=1, feet=3),
        ]:
            self.assertEqual(
                self.post("/checks/measurement", **params).status_code, 400
            )
        go = self.post("/checks/photo", sample=176).location
        self.assertIn(b"PHOTO RESULT", self.client.get(go).data)
        self.assertIn(b"source markings", self.client.get(go).data)
        raw = self.client.get("/pictures/176").data
        self.assertEqual(Image.open(io.BytesIO(raw)).format, "JPEG")
        self.assertEqual(
            self.post(
                "/checks/photo", image=(io.BytesIO(b"bad"), "broken.jpg")
            ).status_code,
            400,
        )
        self.post("/records/4/assign", inspector="Arun")
        go = self.post(
            "/visits/1/records/3/photo", image=(io.BytesIO(raw), "track.jpg")
        ).location
        self.assertIn(b"Return to visit 1", self.client.get(go).data)
        self.assertIn(b"track.jpg", self.client.get("/visits/1").data)
        with sqlite3.connect(self.database) as conn:
            key = conn.execute(
                "SELECT check_id FROM evidence WHERE record=3"
            ).fetchone()[0]
            payload = json.loads(
                conn.execute(
                    "SELECT payload FROM checks WHERE id=?", (key,)
                ).fetchone()[0]
            )
            for b in payload["boxes"]:
                self.assertTrue(0 <= b["x"] < 1 and b["x"] + b["w"] <= 1.00001)
                self.assertTrue(0 <= b["y"] < 1 and b["y"] + b["h"] <= 1.00001)
        self.assertEqual(self.client.get(f"/checks/{key}/image").status_code, 200)

    def test_inspection_plain_language_and_photo_followup(self):
        # Pre-upgrade photo payloads are still displayed with the new guidance.
        raw = self.client.get("/pictures/176").data
        with sqlite3.connect(self.database) as conn:
            photo = conn.execute(
                "INSERT INTO checks(kind,image,payload) VALUES ('photo',?,?)",
                (raw, json.dumps({"title": "Test field image", "boxes": []})),
            ).lastrowid
        def view(key):
            return self.client.get(f"/inspect?check={key}").get_data(as_text=True)
        self.assertIn("No areas highlighted", view(photo))
        self.assertIn("Review the original photo", view(photo))
        low = dict(kind="XLEVEL", track_class=5, amplitude=.9, feet=3)
        high = dict(kind="XLEVEL", track_class=5, amplitude=1.24, feet=67)
        endpoint = "/checks/measurement"
        self.assertEqual(self.post(endpoint, photo=photo, **low).status_code, 400)
        self.assertIn("same_spot", self.client.get(f"/inspect?mode=measurement&photo={photo}").get_data(as_text=True))
        for fields, label in [(low, "Follow-up recommended"), (high, "Higher review priority"),
                              (dict(high, feet=9000000), "Priority uncertain")]:
            form = dict(fields, same_spot="yes", photo=photo)
            response = self.post(endpoint, **form)
            self.assertEqual(response.status_code, 303)
            self.assertEqual(self.post(endpoint, **form).location, response.location)
            assessment = self.client.get(response.location).get_data(as_text=True)
            self.assertIn(label, assessment)
            self.assertIn("View photo with assessment", assessment)
            self.assertIn(label, view(photo).split("Recent checks")[0])
        with sqlite3.connect(self.database) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM photo_readings").fetchone(), (3,))
        self.assertIn("At least one reading falls outside", view(photo))

    def test_archive_review_and_measurement_example_stay_separate(self):
        response = self.post("/checks/photo", sample=204)
        page = self.client.get(response.location).get_data(as_text=True)
        self.assertIn("Where to look in the photo", page)
        self.assertIn("Compared with the original photo markings", page)
        self.assertIn("What to do next", page)
        self.assertNotIn("% match", page)
        self.assertNotIn("Group ", page)
        key = int(response.location.split("=")[-1])
        self.assertEqual(self.client.get(f"/inspect?mode=measurement&photo={key}").status_code, 400)
        fields = dict(kind="XLEVEL", track_class=5, amplitude=1.24, feet=67)
        self.assertEqual(self.post("/checks/measurement", photo=key, same_spot="yes", **fields).status_code, 400)
        example = self.client.get("/inspect?mode=measurement&example=1").get_data(as_text=True)
        self.assertIn("Example readings from record 3", example)
        go = self.post("/checks/measurement", **fields).location
        self.assertIn("Higher review priority", self.client.get(go).get_data(as_text=True))
        self.assertIn("3 of 13 highlights match", self.client.get(response.location).get_data(as_text=True))
        self.assertNotIn("Group ", self.client.get("/photos/204/markings").get_data(as_text=True))
        with sqlite3.connect(self.database) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM photo_readings").fetchone(), (0,))

    def test_photo_133_review_and_source_scoped_severity(self):
        first = self.post("/checks/photo", sample=133).location
        other = self.post("/checks/photo", sample=176).location
        again = self.post("/checks/photo", sample=133).location
        body = self.client.get(first).get_data(as_text=True)
        self.assertIn("1 of 5 highlights matches an archive marking", body)
        self.assertIn("original marking 2 in the upper left", body)
        self.assertNotIn("Severity unknown", body)
        self.assertIn("The archive marks 1 spot to inspect", self.client.get(other).get_data(as_text=True))
        url = "/checks/" + first.split("=")[-1] + "/severity"
        entry = dict(grade="Moderate", reviewer="Test reviewer", source="Test report, photo 133", previous="0")
        self.assertEqual(self.post(url, **entry).status_code, 400)
        self.assertEqual(self.post(url, **entry, verified="yes").status_code, 303)
        self.assertEqual(self.post(url, **entry, verified="yes").status_code, 303)
        for link in (first, again):
            html = self.client.get(link).get_data(as_text=True)
            self.assertIn("Reported damage severity", html)
            self.assertIn("Test report, photo 133", html)
        self.assertNotIn("Test report, photo 133", self.client.get(other).get_data(as_text=True))
        entry.update(grade="Severe", verified="yes")
        self.assertEqual(self.post(url, **entry).status_code, 409)
        with sqlite3.connect(self.database) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM photo_severity_reports").fetchone(), (1,))
            version = conn.execute("SELECT max(id) FROM photo_severity_reports").fetchone()[0]
        entry.update(grade="Withdrawn", previous=version)
        self.assertEqual(self.post(url, **entry).status_code, 303)
        self.assertNotIn("Reported damage severity", self.client.get(again).get_data(as_text=True))

    def test_matching_uses_each_original_once(self):
        from src.photo_review import compare_photo
        box = dict(x=.25, y=.25, w=.25, h=.25, group=1)
        annotations = [(1,.25,.25,.5,.5),(2,.5,.5,.75,.75)]
        summary = compare_photo([box, box, dict(box, group=2)], annotations)
        self.assertEqual(summary["matches"], {1: 1})
        self.assertEqual(summary["extra"], 2)
        self.assertEqual([row["number"] for row in summary["missed"]], [2])
        self.assertEqual(compare_photo([], [])["original"], 0)

    def test_browsing_and_invalid_requests(self):
        for url in [
            "/",
            "/records",
            "/visits",
            "/about",
            "/photos?page=2",
            "/photos?group=0&split=test",
            "/photos/176/markings",
            "/records?kind=DIP&priority=RED&line=1",
            "/pictures/133?small=1",
        ]:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        self.assertEqual(self.client.get("/records/23848").status_code, 404)
        self.assertEqual(
            self.client.post(
                "/records/4/assign", data={"inspector": "Arun"}
            ).status_code,
            400,
        )


if __name__ == "__main__":
    unittest.main()
