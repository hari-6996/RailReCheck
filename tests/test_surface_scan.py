import io
import json
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from src.web import ROOT, create_app


class SurfaceScan(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.database = Path(temp.name) / "test.sqlite"
        shutil.copyfile(ROOT / "data/railrecheck.sqlite", self.database)
        self.client = create_app({"DATABASE": self.database, "TESTING": True}).test_client()
        page = self.client.get("/area-grades/", follow_redirects=True)
        self.assertIn(b"Scan a track photo", page.data)
        with self.client.session_transaction() as session:
            self.token = session["token"]

    def scan(self, **fields):
        response = self.client.post("/checks/photo", data=dict(token=self.token, **fields))
        self.assertEqual(response.status_code, 303)
        key = int(response.location.split("=")[-1])
        with sqlite3.connect(self.database) as conn:
            row = conn.execute("SELECT payload FROM checks WHERE id=?", (key,)).fetchone()
        return json.loads(row[0])["surface"], self.client.get(response.location).get_data(as_text=True)

    def test_grades_are_computed_on_samples_and_uploads(self):
        for sample, expected in [(204, 5), (176, 0)]:
            score, page = self.scan(sample=sample)
            self.assertEqual(score["state"], "graded")
            self.assertEqual(score["grade"], expected)
            self.assertIn(f"Grade {expected} <span>of 7</span>", page)
            self.assertIn("Graded surface", page)
            self.assertIn("data:image/jpeg;base64,", page)
        raw = self.client.get("/pictures/204").data
        score, _ = self.scan(image=(io.BytesIO(raw), "another-name.jpg"))
        self.assertEqual(score["grade"], 5)
        with sqlite3.connect(self.database) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM area_grade_labels").fetchone()[0], 0)

    def test_joint_and_blank_get_no_surface_grade(self):
        result, page = self.scan(sample=133)
        self.assertNotIn("grade", result)
        self.assertIn("Surface grade unavailable", page)
        self.assertNotIn('class="scan-scale"', page)
        source = io.BytesIO()
        Image.new("RGB", (500, 300), (92, 93, 94)).save(source, "PNG")
        source.seek(0)
        result, page = self.scan(image=(source, "archive-photo-204.png"))
        self.assertNotIn("grade", result)
        self.assertIn("too little contrast", page)
