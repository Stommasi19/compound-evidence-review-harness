import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from evidence_review.app import app
from evidence_review.audit import AuditStore
from evidence_review.demo import demo_report
from test_gate import REQUEST


class DemoTests(unittest.TestCase):
    def test_demo_exposes_source_and_withholds_direct_binding(self):
        report = demo_report()
        self.assertEqual(len(report.evidence), 4)
        self.assertEqual([row["publishable"] for row in report.decisions], [True, False, True, False])
        self.assertTrue(all(record.source_url.startswith("https://") for record in report.evidence))

    def test_audit_keeps_verdicts_and_source_ids_in_one_run(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "ledger.sqlite3"
            saved = AuditStore(path).save(demo_report())
            connection = sqlite3.connect(path)
            try:
                revision, payload = connection.execute(
                    "SELECT dataset_revision, report_json FROM reviews WHERE run_id = ?", (saved.run_id,)
                ).fetchone()
            finally:
                connection.close()
            record = json.loads(payload)
            self.assertEqual(revision, record["revision"])
            self.assertTrue(record["searches"][0]["returned"])
            self.assertFalse(record["decisions"][1]["publishable"])

    def test_web_demo_and_unconfigured_live_mode(self):
        with patch.dict(os.environ, {"REVIEW_MODEL": "", "EVIDENCE_FILE": ""}):
            with TestClient(app) as client:
                self.assertEqual(client.get("/").status_code, 200)
                result = client.get("/api/demo").json()
                self.assertEqual(result["mode"], "saved example · scripted verification")
                self.assertEqual(client.post("/api/reviews", json=REQUEST.model_dump()).status_code, 503)
