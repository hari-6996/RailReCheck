import json
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from src import area_grades as ag
from src.web import ROOT, create_app


class AreaTraining(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "test.sqlite"
        shutil.copyfile(ROOT / "data/railrecheck.sqlite", self.db)
        self.app = create_app({"DATABASE": self.db, "TESTING": True})
        self.client = self.app.test_client()
        self.client.get("/inspect")
        with self.client.session_transaction() as session:
            self.token = session["token"]

    def post(self, path, **data):
        return self.client.post(path, data=dict(token=self.token, **data))

    def test_real_archive_verification_and_revision(self):
        status = self.client.get("/area-grades/training").get_data(as_text=True)
        self.assertIn("0 usable areas", status)
        self.post("/area-grades/train")
        url = "/area-grades/mark/133/1"
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.get(url + "/detail").mimetype, "image/jpeg")
        self.assertEqual(self.client.get("/area-grades/mark/133/999").status_code, 404)
        fields = {
            "reviewer": "Test only",
            "grade": "Moderate",
            "evidence": "Unit test fixture",
            "previous": 0,
        }
        self.assertEqual(self.post(url, **fields).status_code, 400)
        fields["verified"] = "yes"
        for _ in range(2):
            self.assertEqual(self.post(url, **fields).status_code, 303)
        with sqlite3.connect(self.db) as c:
            revision, count = c.execute(
                "SELECT max(id),count(*) FROM area_grade_labels"
            ).fetchone()
            self.assertEqual(count, 1)
            self.assertEqual(
                c.execute("SELECT count(*) FROM area_grade_model").fetchone()[0], 0
            )
        self.assertIn(
            "1 usable area", self.client.get("/area-grades/training").get_data(as_text=True)
        )
        self.assertEqual(
            self.post(url, **dict(fields, grade="Cannot tell")).status_code, 409
        )
        self.assertEqual(
            self.post(
                url, **dict(fields, grade="Cannot tell", previous=revision)
            ).status_code,
            303,
        )
        self.assertIn(
            "0 usable areas", self.client.get("/area-grades/training").get_data(as_text=True)
        )
        check = self.post("/checks/photo", sample=133).location
        self.assertIn(
            "Surface grade unavailable",
            self.client.get(check + "&area=1").get_data(as_text=True),
        )
        key = check.split("=")[1]
        self.assertEqual(
            self.client.get(f"/area-grades/check/{key}/1").status_code, 200
        )

    def test_grouping_repeats(self):
        a = ag.sequence_name("train/images/visit_mp4-0017_jpg.rf.abc.jpg")
        b = ag.sequence_name("test/images/visit_mp4-0057_jpg.rf.xyz.jpg")
        self.assertEqual(a, b)
        self.assertEqual(ag.partition(a), ag.partition(b))
        self.assertEqual(
            ag.sequence_name("train/images/IMG_20201114_2230_jpg.rf.a.jpg"),
            "img_20201114",
        )

    def test_training_publication_prediction_and_staleness(self):
        # Isolated pixel fixtures exercise the program, never model or report field performance.
        train_group = [s for s in map(str, range(60)) if ag.partition(s) == "Training"][
            :3
        ]
        test_group = [s for s in map(str, range(60)) if ag.partition(s) == "Test"][:2]
        colors = [(205, 35, 35), (30, 205, 35), (35, 30, 205)]
        rows = []
        for i, seq in enumerate(train_group + test_group):
            for g, (grade, rgb) in enumerate(zip(ag.LEVELS, colors)):
                color = tuple(v + (i % 3) for v in rgb)
                image = Image.new("RGB", (96, 96), color)
                sample = f"photo-{seq}:{g}"
                rows.append(
                    (
                        sample,
                        "crop-" + sample,
                        133,
                        seq,
                        3,
                        grade,
                        "Unit test",
                        "Test only",
                        ag.describe(image).tobytes(),
                    )
                )
        with sqlite3.connect(self.db) as c:
            c.executemany(
                """INSERT INTO area_grade_labels(sample_key,crop_hash,photo,sequence_name,detector_class,
                          grade,reviewer,evidence,features) VALUES (?,?,?,?,?,?,?,?,?)""",
                rows,
            )
        self.assertEqual(self.post("/area-grades/train").status_code, 303)
        with sqlite3.connect(self.db) as c:
            c.row_factory = sqlite3.Row
            report = json.loads(
                c.execute("SELECT report FROM area_grade_model").fetchone()[0]
            )
            self.assertTrue(report["enabled"])
            self.assertEqual((report["training"], report["test"]), (9, 6))
            image = Image.new("RGB", (96, 96), colors[0])
            self.assertEqual(ag.estimate(c, image, 3)["title"], "Minor")
            self.assertEqual(ag.estimate(c, image, 2)["state"], "review")
            c.execute(
                """INSERT INTO area_grade_labels(sample_key,crop_hash,photo,sequence_name,detector_class,
                      grade,reviewer,evidence,features) VALUES (?,?,?,?,?,?,?,?,?)""",
                rows[0],
            )
            self.assertEqual(ag.estimate(c, image, 3)["state"], "waiting")
        self.assertIn(
            "Held-out test results",
            self.client.get("/area-grades/training").get_data(as_text=True),
        )

    def test_duplicate_crops_and_mixed_sequence_photos_do_not_cross_split(self):
        train = next(str(i) for i in range(100) if ag.partition(str(i)) == "Training")
        test = next(str(i) for i in range(100) if ag.partition(str(i)) == "Test")
        cases = [
            ("shared:1", "a", train, "Minor"),
            ("shared:2", "b", test, "Minor"),
            ("third:1", "c", train, "Moderate"),
            ("fourth:2", "c", test, "Moderate"),
            ("fifth:1", "d", train, "Severe"),
            ("sixth:1", "d", train, "Minor"),
            ("seventh:1", "e", train, "Severe"),
            ("eighth:2", "e", train, "Severe"),
        ]
        with sqlite3.connect(self.db) as c:
            c.row_factory = sqlite3.Row
            c.executemany(
                """INSERT INTO area_grade_labels(sample_key,crop_hash,sequence_name,grade,photo,
                         detector_class,reviewer,evidence,features) VALUES(?,?,?,?,133,3,'test','test',X'00')""",
                cases,
            )
            accepted = ag.load_labels(c, include_features=False)
            self.assertEqual([r["crop_hash"] for r in accepted], ["e"])
