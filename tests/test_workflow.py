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
            for table in ("evidence", "reviews", "tasks", "visits", "checks"):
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
