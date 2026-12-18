import argparse
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from evidence_review import km12
from evidence_review.config import PACKAGE, recorder_repository
from evidence_review.diann import matrix_results
from evidence_review.mcp_server import create_server
from evidence_review.providers import UnavailableVerifier
from examples.investigate import initial_revision
from examples.capture_codex import agent_instructions, approved_queries, literature_options


class PublicPanelTests(unittest.IsolatedAsyncioTestCase):
    def test_pinned_matrix_rejects_an_edited_reading_before_yielding_any_rows(self):
        with TemporaryDirectory() as folder:
            path, manifest = Path(folder) / "panel.tsv", Path(folder) / "runs.csv"
            manifest.write_text("run,compound,condition,replicate\nrun,C,lysate,1\n")
            path.write_bytes(b"Protein.Group\trun\nP1\t3\nP2\t4\n")
            expected = hashlib.sha256(path.read_bytes()).hexdigest()
            first, second = matrix_results(path, manifest, expected_sha256=expected)
            self.assertEqual([first["value"], second["value"]], ["3", "4"])
            path.write_bytes(b"Protein.Group\trun\nP1\t3\nP2\t9\n")
            with self.assertRaises(ValueError):
                next(matrix_results(path, manifest, expected_sha256=expected))

    def test_public_query_and_vocabulary_exclude_results_and_private_sources(self):
        parser = argparse.ArgumentParser()
        literature_options(parser)
        self.assertEqual(approved_queries(parser.parse_args(["--km12"])), ("EXT_ID:41908584 AND SRC:MED",))
        self.assertFalse(approved_queries(parser.parse_args(["--km12", "--local-only"])))
        prompt = agent_instructions(dataset="km12")
        self.assertIn("DMSO", prompt)
        self.assertNotIn("29751400", prompt)
        with patch.dict(os.environ, {"EVIDENCE_DB": "/private", "EVIDENCE_FILE": "/private.csv"}):
            with recorder_repository("km12") as repo:
                self.assertTrue(repo.search("DMSO", "GSPT1"))
            with self.assertRaises(ValueError), recorder_repository("/private"):
                self.fail("Arbitrary data source accepted")

    def test_bundled_replay_preserves_the_flagged_chromatin_context_offline(self):
        run = json.loads((PACKAGE / "web" / "codex-km12.json").read_text())
        revision = initial_revision(run, [])
        self.assertEqual(revision.dataset, "km12")
        self.assertEqual(len([r for r in revision.evidence.values() if r.measurement]), 35)
        finding = revision.findings["C13"]
        self.assertFalse(finding.verdict.publishable)
        self.assertEqual(finding.claim.protein, "GSPT1")
        self.assertEqual(finding.claim.compound, "JWJ-01-378")
        self.assertIn("km12-fig4-JWJ-01-378", finding.claim.evidence_ids)
        self.assertIn("km12-chromatin-JWJ-01-378-GSPT1", finding.claim.evidence_ids)
        self.assertIn(29751400, [revision.evidence[key].measurement.value for key in finding.context_ids
                                 if revision.evidence[key].measurement])

    def test_all_measurements_and_matched_lysate_comparisons(self):
        # Reference medians from PXD065035 lysate rows 993 and 1273.
        pairs = {("JWJ-01-378", "NTRK1"): (25741.1, 78025.5), ("CG-428", "NTRK1"): (35433, 78025.5),
                 ("JWJ-01-378", "GSPT1"): (110249, 111014), ("CG-428", "GSPT1"): (74520.6, 111014)}
        with recorder_repository("km12") as repo:
            rows = [row for drug in (*km12.DRUGS, "DMSO") for target in km12.TARGETS
                    for row in repo.search(drug, target) if row.measurement]
            self.assertEqual(len({row.evidence_id for row in rows}), 35)
            for row in rows:
                self.assertEqual(row.measurement.origin, "reference")
                self.assertIn(row.measurement.source_sha256, km12.MATRICES.values())
                self.assertEqual(repo.get(row.evidence_id), row)
            for pair, (drug, control) in pairs.items():
                result, = [r for r in repo.search(*pair)
                           if r.assay_type == "descriptive_comparison" and "lysate" in r.assay_context]
                self.assertIn(f"{100 * drug / control:.1f}%", result.observation)

    async def test_chromatin_keeps_extreme_replicate_and_does_not_impute_the_missing_reading(self):
        with recorder_repository("km12") as repo:
            server = create_server(repository=repo, verifier=UnavailableVerifier())
            for target, count in (("GSPT1", 3), ("NTRK1", 2)):
                pair = dict(compound="JWJ-01-378", protein=target)
                _, page = await server.call_tool("search_evidence", pair)
                chromatin = [r for r in page["records"] if "chromatin" in r["assay_context"]]
                values = {r["measurement"]["replicate"]: r["measurement"]["value"]
                          for r in chromatin if "measurement" in r}
                self.assertEqual(len(values), count)
                summary, = [r for r in chromatin if r["assay_type"] == "descriptive_comparison"]
                self.assertNotIn("%", summary["observation"])
                if target == "GSPT1":
                    self.assertEqual(values["2"], 29751400)
                    self.assertIn("scientist", summary["observation"])
                else:
                    self.assertNotIn("2", values)
                    self.assertIn("missing", summary["observation"])
                _, check = await server.call_tool("verify_claim", dict(
                    **pair, claim_kind="direct_binding", statement="This establishes direct binding.",
                    evidence_ids=[r["evidence_id"] for r in page["records"]],
                ))
                self.assertEqual((check["status"], check["verifier"]), ("insufficient", "ledger"))
