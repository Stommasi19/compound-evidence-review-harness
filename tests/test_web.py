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
from evidence_review.demo import DemoDrafter, DemoVerifier, demo_report
from evidence_review.review import DraftError
from test_gate import REQUEST


class DemoTests(unittest.TestCase):
    def test_demo_exposes_source_and_withholds_direct_binding(self):
        report = demo_report()
        self.assertEqual(len(report.evidence), 4)
        self.assertEqual([row["publishable"] for row in report.decisions], [True, False, True, False])
        self.assertTrue(all(record.source_url.startswith("https://") for record in report.evidence))
        self.assertEqual(report.steps[0].title, "Question")
        tool_step = next(step for step in report.steps if step.title == "Tool call · get_source")
        self.assertEqual(tool_step.evidence[0].evidence_id, "decryptm-afatinib-erk-binding")
        self.assertTrue(any(step.title == "Verification · Held · insufficient" for step in report.steps))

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

    def test_live_review_respects_accept_preferences(self):
        cases = [
            ("application/json", "application/json"),
            ("*/*", "application/json"),
            ("application/json, application/x-ndjson;q=0", "application/json"),
            ("application/x-ndjson;q=bad", "application/json"),
            ("application/x-ndjson;q=0.4", "application/x-ndjson"),
            ("Application/X-NDJSON", "application/x-ndjson"),
            ("application/x-ndjson;Q=0.2, application/json;q=0.8", "application/json"),
            ("application/json;q=0.2, application/x-ndjson;q=0.8", "application/x-ndjson"),
            ("application/x-ndjson;q=0.2, */*", "application/json"),
            ("application/x-ndjson-extra", "application/json"),
        ]
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {
            "EVIDENCE_FILE": "", "REVIEW_LEDGER": str(Path(tmp) / "ledger.sqlite3"),
        }), patch("evidence_review.app.configured_drafter", return_value=DemoDrafter()), patch(
            "evidence_review.app.configured_verifier", return_value=DemoVerifier()
        ):
            with TestClient(app) as client:
                for accept, expected in cases:
                    with self.subTest(accept=accept):
                        response = client.post("/api/reviews", json=REQUEST.model_dump(), headers={"Accept": accept})
                        self.assertEqual(response.status_code, 200)
                        self.assertEqual(response.headers["content-type"], expected)
                        if expected == "application/json":
                            self.assertTrue(response.json()["run_id"])
                        else:
                            self.assertEqual(json.loads(response.text.splitlines()[-1])["type"], "report")

    def test_live_review_streams_question_tools_and_verdict_before_report(self):
        with TemporaryDirectory() as tmp, patch.dict(os.environ, {
            "EVIDENCE_FILE": "", "REVIEW_LEDGER": str(Path(tmp) / "ledger.sqlite3"),
        }), patch("evidence_review.app.configured_drafter", return_value=DemoDrafter()), patch(
            "evidence_review.app.configured_verifier", return_value=DemoVerifier()
        ):
            with TestClient(app) as client:
                with client.stream(
                    "POST", "/api/reviews", json=REQUEST.model_dump(), headers={"Accept": "application/x-ndjson"},
                ) as response:
                    self.assertEqual(response.status_code, 200)
                    events = [json.loads(line) for line in response.iter_lines()]
        steps = [event["step"] for event in events[:-1]]
        self.assertEqual(steps[0]["detail"], REQUEST.question)
        self.assertEqual(events[-1]["type"], "report")
        self.assertEqual(events[-1]["report"]["steps"], steps)
        self.assertTrue(events[-1]["report"]["run_id"])
        self.assertIn("Tool call · get_source", [step["title"] for step in steps])

    def test_failed_stream_preserves_steps_without_returning_a_report(self):
        class FailingDrafter:
            def draft(self, request, call):
                raise DraftError("Controlled provider failure.")

        with patch.dict(os.environ, {"EVIDENCE_FILE": ""}), patch(
            "evidence_review.app.configured_drafter", return_value=FailingDrafter()
        ):
            with TestClient(app) as client:
                response = client.post(
                    "/api/reviews", json=REQUEST.model_dump(), headers={"Accept": "application/x-ndjson"},
                )
        events = [json.loads(line) for line in response.text.splitlines()]
        self.assertEqual(events[0]["step"]["title"], "Question")
        self.assertEqual(events[-1], {"type": "error", "message": "Controlled provider failure."})
        self.assertNotIn("report", [event["type"] for event in events])
