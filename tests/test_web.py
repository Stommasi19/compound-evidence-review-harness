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
from evidence_review.config import public_repository
from evidence_review.demo import DemoDrafter, DemoVerifier, demo_report, main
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

    def test_stat6_control_and_predictions_remain_distinct(self):
        report = demo_report("stat6")
        self.assertEqual(report.gaps, [])
        self.assertEqual([row["publishable"] for row in report.decisions], [True, True, True, False])
        self.assertEqual(report.decisions[-1]["verdict"]["verifier"], "ledger")
        self.assertEqual(report.decisions[-1]["verdict"]["status"], "insufficient")
        sources = {record.evidence_id: record.source_url for record in report.evidence}
        self.assertEqual(sources["pdb-9big"], "https://www.rcsb.org/structure/9BIG")
        self.assertTrue(sources["ptarmigan-pfizer-sh2"].endswith("741295v1.full#F6"))
        self.assertTrue(sources["ptarmigan-ak1690"].endswith("741295v1.full#F12"))

    def test_menin_degradation_review_includes_the_omitted_fraction(self):
        report = demo_report("menin")
        self.assertEqual([row["publishable"] for row in report.decisions], [True, False, True, False])
        held = [step for step in report.steps if step.title == "Verification · Held · insufficient"]
        self.assertEqual(len(held), 2)
        for compound, step in zip(report.request.compounds, held):
            self.assertEqual({row.compound for row in step.evidence}, {compound})
            self.assertEqual(len(step.evidence), 2)
            self.assertTrue(all(row.source_url.endswith("659727v2.full#F5") for row in step.evidence))

    def test_public_examples_are_independent_of_configured_data(self):
        from evidence_review.config import PUBLIC_DATA
        with patch.dict(os.environ, {"EVIDENCE_FILE": str(PUBLIC_DATA), "EVIDENCE_NAME": "Private lab"}):
            with TestClient(app) as client:
                with patch("evidence_review.demo.public_repository", wraps=public_repository) as load:
                    reports = client.get("/api/examples").json()
                    load.assert_called_once_with()
                self.assertEqual(set(reports), {"stat6", "menin", "erk"})
                self.assertEqual(client.get("/api/demo").json(), reports["erk"])
                self.assertTrue(all(report["dataset"] != "Private lab" for report in reports.values()))

    def test_static_build_preserves_previous_demo_on_failure(self):
        with TemporaryDirectory() as tmp, patch("sys.argv", ["demo", "--output", tmp]):
            output = Path(tmp)
            previous = {"review.js": "old script", "demo.json": "{}", "CNAME": "example.org"}
            for name, text in previous.items():
                (output / name).write_text(text)

            with patch("evidence_review.config.PUBLIC_DATA", output / "missing.csv"):
                with self.assertRaises(FileNotFoundError):
                    main()
            self.assertEqual({file.name: file.read_text() for file in output.iterdir()}, previous)

            # A directory where a file should go must survive a failed publish.
            (output / "styles.css").mkdir()
            with self.assertRaises(OSError):
                main()
            self.assertTrue((output / "styles.css").is_dir())
            (output / "styles.css").rmdir()
            self.assertEqual({file.name: file.read_text() for file in output.iterdir()}, previous)

            main()
            reports = json.loads((output / "examples.json").read_text())
            self.assertEqual(set(reports), {"stat6", "menin", "erk"})
            self.assertEqual(json.loads((output / "demo.json").read_text()), reports["erk"])
            self.assertIn("examples.json", (output / "review.js").read_text())
            self.assertEqual((output / "CNAME").read_text(), "example.org")
