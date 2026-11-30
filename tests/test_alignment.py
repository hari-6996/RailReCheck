import io
import json
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from src.web import ROOT, create_app


class AlignmentWorkflow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.database = Path(temp.name) / "case.sqlite"
        shutil.copyfile(ROOT / "data/railrecheck.sqlite", self.database)
        self.client = create_app(
            {"DATABASE": self.database, "TESTING": True}
        ).test_client()
        self.client.get("/inspect")
        with self.client.session_transaction() as session:
            self.token = session["token"]

    def test_old_check_gets_one_alignment_result_and_preserves_prior_info(self):
        prior = dict(
            title="Saved inspection",
            boxes=[],
            surface=dict(state="unavailable", reason="Side view"),
        )
        raw = self.client.get("/pictures/176").data
        with sqlite3.connect(self.database) as db:
            key = db.execute(
                "INSERT INTO checks(kind,image,payload) VALUES('photo',?,?)",
                (raw, json.dumps(prior)),
            ).lastrowid
        finding = dict(state="flagged", region=dict(x=0.35, y=0.4, w=0.25, h=0.2))
        with patch("src.web.alignment.evaluate", return_value=finding) as predict:
            for _ in range(2):
                page = self.client.get(f"/inspect?check={key}").get_data(as_text=True)
                self.assertIn("Possible rail break or sideways shift", page)
                self.assertIn('class="alignment-marker"', page)
                self.assertIn('id="show-boxes"', page)
            self.assertEqual(predict.call_count, 1)
        with sqlite3.connect(self.database) as db:
            saved = json.loads(
                db.execute("SELECT payload FROM checks WHERE id=?", (key,)).fetchone()[
                    0
                ]
            )
        self.assertEqual(saved, dict(prior, alignment=finding))

    def test_blank_upload_is_inconclusive(self):
        raw = io.BytesIO()
        Image.new("RGB", (280, 170), (201, 201, 201)).save(raw, "PNG")
        raw.seek(0)
        response = self.client.post(
            "/checks/photo", data={"token": self.token, "image": (raw, "camera.png")}
        )
        self.assertEqual(response.status_code, 303)
        page = self.client.get(response.location).get_data(as_text=True)
        self.assertIn("Track alignment unclear", page)
        self.assertNotIn('class="alignment-marker"', page)
