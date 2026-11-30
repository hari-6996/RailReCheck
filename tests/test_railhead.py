import io
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from src.web import ROOT, create_app


class DamageAssessment(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.database=Path(folder.name)/"test.sqlite"
        shutil.copyfile(ROOT/"data/railrecheck.sqlite",self.database)
        self.client=create_app({"DATABASE":self.database,"TESTING":True}).test_client()
        self.client.get("/inspect")
        with self.client.session_transaction() as session:
            self.token=session["token"]

    def post(self,path,**data):
        return self.client.post(path,data=dict(token=self.token,**data))

    def test_four_examples_and_uploaded_photo(self):
        for slug,title in {"surface":"No squat pattern","joint":"Rail joint pattern","squat":"Squat pattern","severe":"Severe squat pattern"}.items():
            page=self.client.get("/inspect/railhead?example="+slug)
            self.assertIn("<h3>"+title+"</h3>",page.get_data(as_text=True))
        raw=(ROOT/"static/railhead/severe.png").read_bytes()
        go=self.post("/checks/photo",image=(io.BytesIO(raw),"camera.png")).location
        self.assertIn("<h3>Severe squat pattern</h3>",self.client.get(go).get_data(as_text=True))
        self.assertEqual(self.client.get("/inspect/railhead?example=invalid").status_code,404)

    def test_area_scoping_versioning_and_crop(self):
        go=self.post("/checks/photo",sample=133).location
        self.assertIn("Surface grade unavailable",self.client.get(go).get_data(as_text=True))
        key=go.split("=")[1]
        base=f"/checks/{key}/areas/"
        self.assertEqual(self.client.get(base+"1/crop").mimetype,"image/jpeg")
        self.assertEqual(self.client.get(base+"6/crop").status_code,404)
        fields=dict(previous=0,grade="Moderate",reviewer="Demo inspector",note="Observation for spot one")
        url=base+"1/review"
        self.assertEqual(self.post(url,**dict(fields,grade="Other")).status_code,400)
        self.assertEqual(self.post(url,**fields).status_code,303)
        self.assertEqual(self.post(url,**fields).status_code,303)
        self.assertIn(fields["note"],self.client.get(go+"&area=1").get_data(as_text=True))
        self.assertNotIn(fields["note"],self.client.get(go+"&area=2").get_data(as_text=True))
        with sqlite3.connect(self.database) as conn:
            version,count=conn.execute("SELECT max(id),count(*) FROM photo_area_reviews WHERE check_id=?", (key,)).fetchone()
        self.assertEqual(count,1)
        self.assertEqual(self.post(url,**dict(fields,grade="Severe")).status_code,409)
        self.assertEqual(self.post(url,**dict(fields,grade="Cannot tell",previous=version)).status_code,303)
