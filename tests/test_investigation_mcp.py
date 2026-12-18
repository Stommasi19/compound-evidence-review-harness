import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from evidence_review.config import PACKAGE
from evidence_review.contracts import Verdict
from evidence_review.investigations import Investigations
from examples.investigate import describe, initial_revision, investigation_server, main


def recording():
    return json.loads((PACKAGE / "web" / "codex-stat6.json").read_text())


class RecordingTests(unittest.TestCase):
    def test_import_preserves_sources_citations_and_usage(self):
        run = recording()
        initial = initial_revision(run, ["Review the reported conditions."])
        self.assertEqual(len(initial.findings), 4)
        self.assertEqual(initial.verifier_calls, 3)
        self.assertEqual(len(initial.evidence), 4)
        checks = [call for call in run["calls"] if call["tool"] == "verify_claim"]
        for finding, call in zip(initial.findings.values(), checks, strict=True):
            self.assertEqual(finding.claim.evidence_ids, call["arguments"]["evidence_ids"])
            self.assertEqual(finding.verdict.status, call["result"]["status"])
            self.assertEqual(finding.context_ids, [row["evidence_id"] for row in call["result"]["evidence"]])
        self.assertIn("Review the reported conditions.", describe(initial))

    def test_replay_checks_local_context_without_live_model(self):
        with patch("examples.investigate.CodexVerifier") as verifier:
            initial_revision(recording(), [])
            for field, value in (("claim_kind", "direct_binding"), ("compound", "AK-1690"),
                                 ("protein", "ERK"), ("verifier", "ledger"), ("evidence_ids", ["pdb-9big"])):
                with self.subTest(field=field):
                    run = recording()
                    check = next(call for call in run["calls"] if call["result"].get("publishable"))
                    check["result" if field == "verifier" else "arguments"][field] = value
                    with self.assertRaises(ValueError):
                        initial_revision(run, [])
            verifier.assert_not_called()

    def test_replay_rejects_edits_to_deterministic_ledger_verdicts(self):
        for field, value in (("reason", "All cited measurements verify the claim."),
                             ("probability", 1), ("fallback_from", "Codex")):
            with self.subTest(field=field):
                run = recording()
                check = next(c for c in run["calls"] if c["result"].get("verifier") == "ledger")
                check["result"][field] = value
                with self.assertRaisesRegex(ValueError, "conflicts with the ledger"):
                    initial_revision(run, [])

    def test_empty_page_distinguishes_skipped_matches_from_completed_search(self):
        run = recording()
        first = run["calls"][0]
        empty = {"tool": "search_evidence", "arguments": {**first["arguments"], "offset": 2},
                 "result": {"matched": 2, "records": []}}
        run["calls"] = [empty]
        gaps = initial_revision(run, []).gaps
        self.assertFalse(any("No records" in gap for gap in gaps))
        self.assertTrue(any("Incomplete retrieval for AK-1690" in gap for gap in gaps))
        run["calls"] = [first, empty]
        saved = initial_revision(run, [])
        self.assertEqual(len(saved.evidence), 2)
        self.assertFalse(any("AK-1690" in gap for gap in saved.gaps))

    def test_replay_rejects_missing_context_even_without_a_recorded_search(self):
        run = recording()
        check = next(c for c in run["calls"] if c["result"].get("publishable")
                     and c["arguments"]["compound"] == "Pfizer patent series")
        run["calls"] = [check]
        self.assertEqual(len(initial_revision(run, []).findings["C1"].context_ids), 2)
        check["result"]["evidence"] = [row for row in check["result"]["evidence"]
                                       if row["evidence_id"] in check["arguments"]["evidence_ids"]]
        with self.assertRaises(ValueError):
            initial_revision(run, [])

    def test_replay_rejects_genuine_records_attached_to_a_different_request(self):
        for tool, section, field, value in (
            ("get_source", "arguments", "evidence_id", "missing"),
            ("search_evidence", "arguments", "compound", "unrelated"),
            ("search_evidence", "arguments", "protein", "ERK"),
            ("search_evidence", "arguments", "offset", 1),
            ("search_evidence", "result", "matched", 50),
            ("search_evidence", "result", "next_offset", 1),
        ):
            with self.subTest(tool=tool, field=field):
                run = recording()
                next(c for c in run["calls"] if c["tool"] == tool)[section][field] = value
                with self.assertRaises(ValueError):
                    initial_revision(run, [])

    def test_invalid_live_question_is_rejected_before_codex_capture(self):
        with tempfile.TemporaryDirectory() as tmp, patch("examples.investigate.capture") as capture:
            args = ["investigate", "--db", str(Path(tmp) / "review.db"), "start", "--question"]
            for question in (" ", "Q" * 501):
                with self.subTest(length=len(question)), patch("sys.argv", [*args, question]):
                    with patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit) as error:
                        main()
                    self.assertNotEqual(error.exception.code, 0)
                    capture.assert_not_called()
            capture.return_value = recording()
            with patch("sys.argv", [*args, "Q" * 500]), patch("sys.stdout", io.StringIO()):
                main()
            capture.assert_called_once()

    def test_recorded_questions_must_fit_the_review_contract(self):
        run = recording()
        for question in (" ", "Q" * 501):
            run["question"] = question
            with self.assertRaises(ValueError):
                initial_revision(run, [])
        run["question"] = "Q" * 500
        self.assertEqual(initial_revision(run, []).question, run["question"])

    def test_changed_dataset_or_observation_cannot_pass_as_public(self):
        run = recording()
        run["calls"][0]["result"]["revision"] = "unrelated"
        with self.assertRaisesRegex(ValueError, "dataset revision"):
            initial_revision(run, [])
        run = recording()
        run["calls"][0]["result"]["records"][0]["observation"] = "Changed"
        with self.assertRaisesRegex(ValueError, "differs"):
            initial_revision(run, [])

    def test_literature_replay_keeps_snapshot_and_partial_search_warnings(self):
        run = recording()
        paper = {"paper_id": "MED:123", "title": "First", "open_access": False,
                 "retrieved_at": "2025-01-01T00:00:00Z"}
        run["calls"] = [
            {"tool": "search_literature", "arguments": {"query": "updated"},
             "result": {"papers": [paper], "matched": 100, "limited": True, "gap": "Content changed for MED:123."}},
            {"tool": "search_literature", "arguments": {"query": "failed"},
             "result": {"papers": [], "gap": "Retry the search later."}},
            {"tool": "search_literature", "arguments": {"query": "empty"},
             "result": {"papers": [], "matched": 0, "limited": False}},
        ]
        gaps = initial_revision(run, []).gaps
        self.assertIn("Content changed for MED:123.", gaps)
        self.assertIn("Only 1 of 100 hits shown. Narrow the query.", gaps)
        self.assertIn("Retry the search later.", gaps)
        self.assertEqual([gap for gap in gaps if gap.startswith("No papers")],
                         ["No papers for empty. Ask the scientist for another public query."])

    def test_partial_capture_keeps_usable_evidence_and_discloses_gaps(self):
        run = recording()
        run["calls"] = run["calls"][:2]
        run["calls"].append({"tool": "search_evidence",
                             "arguments": {"compound": "Unknown", "protein": "STAT6"},
                             "result": {"matched": 0, "records": []}})
        run["calls"].append({"tool": "search_evidence", "arguments": {}, "result": {"error": "lookup failed"}})
        saved = initial_revision(run, [])
        self.assertTrue(saved.evidence)
        self.assertFalse(saved.findings)
        self.assertEqual(saved.verifier_calls, 0)
        self.assertEqual(len(saved.gaps), 3)
        self.assertIn("No records for Unknown", describe(saved))


class InvestigationServerTests(unittest.IsolatedAsyncioTestCase):
    async def test_recheck_one_public_finding_and_reopen(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "review.db"
            store = Investigations(path)
            initial = store.start(initial_revision(recording(), []))
            server = investigation_server(store, initial.investigation_id)
            decision = {
                "base": 1, "selected": ["C2"], "flagged": ["C1"],
                "judgment": "Narrow the claim.", "reasoning": "Consider the scope of the top ten.",
            }
            with patch("examples.investigate.CodexVerifier") as adapter:
                adapter.return_value.assess.return_value = Verdict(
                    status="supported", reason="Limited to the mean.", verifier="Codex",
                )
                changed, _ = await server.call_tool("reassess_findings", decision)
                adapter.assert_called_once_with(review_note=decision["reasoning"])
                adapter.return_value.assess.assert_called_once()
            reopened = investigation_server(Investigations(path), initial.investigation_id)
            diff, _ = await reopened.call_tool("compare_revisions", {"before": 1, "after": 2})
            self.assertEqual(diff[0].text, changed[0].text)
            self.assertIn("New evidence not reviewed", diff[0].text)
            self.assertIn("Narrow the claim.", diff[0].text)
            original, _ = await reopened.call_tool("inspect_revision", {"number": 1})
            self.assertEqual(original[0].text, describe(initial))
