import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd
from fastapi.testclient import TestClient

from backend import main, tools


class DemoWorkflows(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for module in (main, tools):
            for name, path in list(vars(module).items()):
                if isinstance(path, Path) and path.is_relative_to(main.PROJECT_ROOT / "outputs"):
                    self.enterContext(patch.object(module, name, root / path.relative_to(main.PROJECT_ROOT / "outputs")))
        main.UPLOAD_DIR.mkdir()
        self.client = TestClient(main.app)

    def upload(self, name, content):
        response = self.client.post("/api/upload", files={"file": (name, content)})
        self.assertEqual(response.status_code, 200, response.text[:350])
        return response.json()["dataset"]["file_path"]

    def analyze(self, path):
        request = {"file_path": path}
        inspect = self.client.post("/api/inspect", json=request)
        self.assertEqual(inspect.status_code, 200, inspect.text[:300])
        response = self.client.post("/api/analyze", json=request)
        self.assertEqual(response.status_code, 200, response.text[:350])
        return response.json()

    def test_csv_then_excel(self):
        raw = b"category,revenue\na,10\na,10\nb,11\nc,12\nd,13\ne,14\nf,15\ng,16\nh,17\ni,18\nj,9000\nk,\n"
        path = self.upload("sample.csv", raw)
        result = self.analyze(path)
        self.assertEqual(Path(path).read_bytes(), raw)
        audit = result["cleaning"]
        self.assertEqual((audit["rows_before"], audit["rows_after"]), (12, 11))
        self.assertEqual(len(audit["audit_entries"]), audit["audit_entry_count"])
        self.assertGreater(audit["flag_counts"]["MISSING_NUMERIC"], 0)
        self.assertTrue(result["kpis"])
        self.assertTrue(result["anomalies"])
        cleaned = result["cleaned"]["file_path"]
        book = io.BytesIO()
        pd.DataFrame({"team": ["east", "west"], "cost": [12, 18]}).to_excel(book, index=False)
        other = self.analyze(self.upload("departments.xlsx", book.getvalue()))
        self.assertIn("team", other["cleaned"]["column_names"])
        self.assertNotEqual(cleaned, other["cleaned"]["file_path"])
        rows = self.client.post("/api/datasets/rows", json={"file_path": cleaned}).json()
        self.assertEqual(rows["total"], 11)
        self.assertEqual(float(rows["rows"][-1]["revenue"]), 14.5)

    def test_bad_upload(self):
        for name, data in [("empty.csv", b""), ("bad.xlsx", b"bad"), ("bad.csv", b"col"), ("utf16.csv", b"a\0b\0")]:
            self.assertEqual(self.client.post("/api/upload", files={"file": (name, data)}).status_code, 422)

    def test_reconcile_and_rerun(self):
        a = self.upload("a.csv", b"id,amount,ccy\n1,0.10,USD\n2,4.25,USD\n3,1.11,EUR\n")
        b = self.upload("b.csv", b"ref,total,unit\n1,0.30,USD\n2,4.25,USD\n4,0.33,EUR\n")
        wf = {"name":"month", "mappings":[{"key":"id","amount":"amount","currency":"ccy"},
                                           {"key":"ref","amount":"total","currency":"unit"}]}
        for path in (b, self.upload("new.csv", Path(b).read_bytes())):
            response = self.client.post("/api/workflows/run", json={"files":[a,path], "workflow":wf})
            self.assertEqual(response.status_code, 200, response.text[:200])
            result = response.json()
            pair = result["pairs"][0]
            self.assertEqual(pair["matched"], 1)
            self.assertEqual(pair["exceptions"], 3)
            self.assertEqual(pair["totals"], [{"currency":"USD","net":"0.20","absolute":"0.20"},
                                               {"currency":"EUR","net":"-0.78","absolute":"1.44"}])
            from openpyxl import load_workbook
            report = self.client.get("/api/runs/" + result["run"] + "/report.xlsx")
            book = load_workbook(io.BytesIO(report.content))
            self.assertEqual(book["Exceptions"].max_row, 4)
            self.assertEqual(book["Cleaned Data"]["B2"].value,"0.10")
            self.assertIn("Audit Log", book.sheetnames)

    def test_preclean_export_lineage_and_deletion(self):
        raw = b"id,amount\nA,10\nA,10\nB,11\n"
        path = self.upload("before.csv", raw)
        args = {"file_path":path}
        self.assertEqual(self.client.post("/api/datasets/export/csv", json=args).content, raw)
        from openpyxl import load_workbook
        book = load_workbook(io.BytesIO(self.client.post("/api/datasets/export/xlsx",json=args).content))
        self.assertEqual(book["Original Data"].max_row, 4)
        before = self.client.post("/api/datasets/rows",json=args).json()
        result = self.analyze(path)
        cleaned = Path(result["cleaned"]["file_path"])
        after = self.client.post("/api/datasets/rows",json={"file_path":str(cleaned)}).json()
        self.assertEqual(after["row_ids"], [before["row_ids"][0],before["row_ids"][2]])
        self.assertEqual(self.client.request("DELETE","/api/datasets/upload",json=args).status_code,200)
        self.assertFalse(cleaned.exists())
        self.assertFalse(Path(path).exists())
