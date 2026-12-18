import csv
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from evidence_review.assays import AssayRepository, build_snapshot, read_table
from evidence_review.config import configured_repository, configured_verifier
from evidence_review.contracts import ClaimSet, ReviewInput
from evidence_review.mcp_server import create_server
from evidence_review.review import review
from evidence_review.providers import UnavailableVerifier

PLATE = Path(__file__).parents[1] / "examples/assays/plate.csv"


class AssayTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "results #1.sqlite3"
        self.rows = list(read_table(PLATE))

    def open(self):
        repo = AssayRepository(self.db)
        self.addCleanup(repo.close)
        return repo

    def test_reopen_and_resolve_processed_inputs(self):
        self.assertEqual(build_snapshot(self.db, [read_table(PLATE)]), 3)
        repo = self.open()
        mean, first, second = repo.search("EXAMPLE A", "Target X")
        self.assertEqual(first.measurement.value, 0)
        self.assertEqual(first.measurement.unit, "RFU")
        self.assertEqual(mean.measurement.value, 156.35)
        self.assertEqual(mean.measurement.source_row, 4)
        self.assertEqual(mean.source_url, "urn:sha256:" + mean.measurement.source_sha256)
        reopened = self.open()
        self.assertEqual(reopened.revision, repo.revision)
        self.assertEqual({reopened.get(key) for key in mean.measurement.derived_from}, {first, second})
        with self.assertRaises(sqlite3.OperationalError):
            repo._db.execute("DELETE FROM measurements")
        self.assertIsNone(repo.get("missing"))
        self.assertFalse(repo.search("Example A", "Other"))
        with self.assertRaises(FileExistsError):
            build_snapshot(self.db, [read_table(PLATE)])
        self.assertEqual(self.open().get(mean.evidence_id), mean)

    def test_bad_inputs_publish_nothing(self):
        for change in ({"value": "NaN"}, {"value": "inf"}, {"value": ""}, {"unit": ""},
                       {"stage": "assumed"}, {"protein": "Other"}, {"derived_from": ("mean",)},
                       {"assay": "other"}, {"source_url": "file:///private"}, {"result_id": "A2"}):
            with self.subTest(change=change), self.assertRaises((ValueError, sqlite3.IntegrityError)):
                build_snapshot(self.db, [[{**self.rows[0], **change}, *list(read_table(PLATE))[1:]]])
            self.assertFalse(self.db.exists())
        with self.assertRaises(ValueError):
            build_snapshot(self.db, [read_table(PLATE), []])
        self.assertFalse(self.db.exists())

    def test_construct_qualifiers_do_not_identify_a_target(self):
        rows = [dict(row, protein=f"Target {target} (mutant)") for row, target in zip(self.rows, "XY")]
        build_snapshot(self.db, [rows])
        repo = self.open()
        self.assertFalse(repo.search("Example A", "mutant"))
        self.assertFalse(repo.search("Example A", "Target X"))
        row, = repo.search("Example A", "target x (MUTANT)")
        self.assertEqual(row.measurement.result_id, "A1")

    def test_source_rows_point_to_the_first_physical_line(self):
        from evidence_review.diann import matrix_results

        plate = self.db.parent / "plate.csv"
        plate.write_text(PLATE.read_text().replace("\n", "\n\n", 1).replace("W1,example", 'W1,"first\nwell"'))
        matrix = self.db.parent / "matrix.tsv"
        matrix.write_text("Protein.Group\tS1\tS2\n\nG1\t3\t4\n")
        build_snapshot(self.db, [read_table(plate), matrix_results(matrix, PLATE.with_name("samples.csv"))])
        repo = self.open()
        mean, first, second = repo.search("Example A", "Target X")
        self.assertEqual([r.measurement.source_row for r in (first, second, mean)], [3, 5, 6])
        self.assertEqual([r.measurement.source_row for r in repo.search("Example A", "G1")], [3, 3])

    def test_nonzero_readings_cannot_underflow_to_zero(self):
        from evidence_review.diann import matrix_results

        matrix = self.db.parent / "matrix.tsv"
        for value in ("1e-4000", "-1e-4000"):
            matrix.write_text(f"Protein.Group\tS1\tS2\nG1\t{value}\t4\n")
            for source, rows in (("plate", [dict(self.rows[0], value=value)]),
                                 ("matrix", matrix_results(matrix, PLATE.with_name("samples.csv")))):
                with self.subTest(source=source, value=value):
                    db = self.db.parent / f"{source}-{value}.db"
                    with self.assertRaises(ValueError):
                        build_snapshot(db, [rows])
                    self.assertFalse(db.exists())

    def test_new_file_has_new_identity_and_preserves_previous_run(self):
        build_snapshot(self.db, [read_table(PLATE)])
        first = self.open()
        old = first.search("Example A", "Target X")[2]
        changed = self.db.parent / PLATE.name
        changed.write_text(PLATE.read_text().replace("312.7", "313.8"))
        self.db = self.db.with_name("second.db")
        build_snapshot(self.db, [read_table(changed)])
        new = self.open()
        self.assertNotEqual(first.revision, new.revision)
        self.assertIsNone(new.get(old.evidence_id))
        self.assertEqual(first.get(old.evidence_id).measurement.value, 312.7)

    async def test_only_processed_affinity_can_reach_binding_verifier(self):
        rows = [{**self.rows[0], "run_id": "run2", "assay": "binding", "result_id": str(i),
                 "stage": stage, "metric": metric, "unit": unit, "relation": relation, "value": "1.2"}
                for i, (stage, metric, unit, relation) in enumerate([
                    ("raw", "signal", "RFU", "="), ("processed", "Kd", "nM", ">"),
                    ("processed", "Kd", "RFU", "="), ("processed", "IC50", "nM", "="),
                    ("processed", "Kd", "nM", "="),
                ])]
        build_snapshot(self.db, [read_table(PLATE), rows])
        repo = self.open()
        verifier = Mock(wraps=UnavailableVerifier())
        server = create_server(repository=repo, verifier=verifier)
        pair = {"compound": "Example A", "protein": "Target X"}
        _, results = await server.call_tool("search_evidence", pair)
        self.assertEqual(results["matched"], 8)
        for row in results["records"]:
            _, result = await server.call_tool("verify_claim", {
                **pair, "statement": "Direct binding.", "claim_kind": "direct_binding",
                "evidence_ids": [row["evidence_id"]],
            })
            expected = "unavailable" if row["measurement"]["result_id"] == "4" else "insufficient"
            self.assertEqual(result["status"], expected)
        verifier.assess.assert_called_once()

    def test_private_configuration_is_explicit(self):
        build_snapshot(self.db, [read_table(PLATE)])
        with patch.dict(os.environ, {"EVIDENCE_DB": str(self.db), "REVIEW_MODEL": "remote",
                                    "TYPESAFE_API_KEY": "blocked", "OPENAI_API_KEY": "blocked"}, clear=True):
            repo = configured_repository()
            self.addCleanup(repo.close)
            self.assertIsInstance(repo, AssayRepository)
            self.assertIsInstance(configured_verifier(), UnavailableVerifier)
            with patch.dict(os.environ, {"EVIDENCE_FILE": str(PLATE)}), self.assertRaises(ValueError):
                configured_repository()

    def test_matrix_and_plate_are_separate_readouts_for_one_target(self):
        from evidence_review.diann import matrix_results

        matrix = PLATE.with_name("matrix.tsv")
        samples = PLATE.with_name("samples.csv")
        count = build_snapshot(self.db, [read_table(PLATE), matrix_results(matrix, samples)])
        self.assertEqual(count, 6)
        repo = self.open()
        rows = repo.search("Example A", "Target X")
        self.assertEqual({r.assay_type for r in rows}, {"raw_signal", "processed_result", "protein_abundance"})
        first, second = [r for r in rows if r.assay_type == "protein_abundance"]
        self.assertEqual(first.measurement.value, 241.25)
        self.assertEqual(second.measurement.replicate, "2")
        self.assertEqual(second.measurement.origin, "synthetic")
        self.assertNotEqual(first.measurement.manifest_sha256, first.measurement.source_sha256)
        self.assertFalse(repo.search("Example A", "Target Y"))
        self.assertEqual(len(repo.search("Example A", "G2;G3")), 1)
        changed = self.db.parent / "samples.csv"
        changed.write_text(samples.read_text().replace("example", "new condition"))
        self.db = self.db.with_name("changed.db")
        build_snapshot(self.db, [matrix_results(matrix, changed)])
        self.assertIsNone(self.open().get(first.evidence_id))

    def test_unterminated_quotes_cannot_publish_partial_runs(self):
        from evidence_review.diann import matrix_results

        matrix = self.db.parent / "matrix.tsv"
        samples = self.db.parent / "samples.csv"
        for source in ("manifest", "matrix"):
            with self.subTest(source=source):
                replicate = '"1' if source == "manifest" else "1"
                reading = '"4' if source == "matrix" else "4"
                samples.write_text(f"run,compound,condition,replicate\nS1,C,test,{replicate}\nS2,C,test,2\n")
                matrix.write_text(f"Protein.Group\tS1\tS2\nG1\t3\t{reading}")
                db = self.db.parent / f"{source}.db"
                with self.assertRaises((csv.Error, ValueError)):
                    build_snapshot(db, [matrix_results(matrix, samples)])
                self.assertFalse(db.exists())

    def test_missing_matrix_column_is_not_an_empty_measurement(self):
        from evidence_review.diann import matrix_results

        bad = self.db.parent / "matrix.tsv"
        bad.write_text("Protein.Group\tS1\tS2\nG1\t72\n")
        with self.assertRaises(ValueError):
            build_snapshot(self.db, [matrix_results(bad, PLATE.with_name("samples.csv"))])
        self.assertFalse(self.db.exists())

    async def test_public_recorder_keeps_measurement_during_recheck(self):
        from evidence_review.config import recorder_repository
        from evidence_review.contracts import Verdict
        from evidence_review.investigations import Challenge, Investigations
        from examples.investigate import initial_revision, recheck

        verifier = Mock()
        verifier.assess.return_value = Verdict(status="supported", reason="Reported affinity.", verifier="Codex")
        pair = {"compound": "Dasatinib", "protein": "EPHA2"}
        calls = []
        with patch.dict(os.environ, {"EVIDENCE_DB": "untrusted.db"}), recorder_repository("bindingdb") as repo:
            server = create_server(repository=repo, verifier=verifier)
            _, data = await server.call_tool("search_evidence", pair)
            calls.append(dict(tool="search_evidence", arguments=pair, result=data))
            row, = data["records"]
            self.assertEqual(row["measurement"]["value"], 0.85)
            self.assertEqual(row["measurement"]["result_id"], "50897906")
            args = dict(**pair, statement="A binding value is reported for the domain.", claim_kind="direct_binding",
                        evidence_ids=[row["evidence_id"]])
            _, check = await server.call_tool("verify_claim", args)
            calls.append(dict(tool="verify_claim", arguments=args, result=check))
        run = dict(format="codex-mcp-v1", dataset="bindingdb", calls=calls, answer="See result.", question="Affinity?")
        store = Investigations(self.db)
        first = store.start(initial_revision(run, []))
        with patch("examples.investigate.CodexVerifier", return_value=verifier):
            recheck(store, first.investigation_id, 1, Challenge(
                selected=["C1"], judgment="Check", reasoning="Limit to the reported construct."))
        second = store.read(first.investigation_id)
        self.assertEqual(second.evidence, first.evidence)
        self.assertEqual(second.verifier_calls, 1)
        self.assertEqual(second.dataset, "bindingdb")
        self.assertEqual(verifier.assess.call_count, 2)
        row["measurement"]["value"] = 8.5
        with self.assertRaises(ValueError):
            initial_revision(run, [])

    async def test_all_raw_replicates_are_inspectable_across_pages(self):
        rows = [dict(self.rows[0], result_id=f"row-{i:02d}", replicate=str(i), value=str(i)) for i in range(30)]
        build_snapshot(self.db, [rows])
        server = create_server(repository=self.open(), verifier=UnavailableVerifier())
        pair = {"compound": "Example A", "protein": "Target X"}
        _, first = await server.call_tool("search_evidence", pair)
        _, last = await server.call_tool("search_evidence", dict(**pair, offset=first["next_offset"]))
        self.assertEqual(first["matched"], 30)
        self.assertNotIn("next_offset", last)
        combined = first["records"] + last["records"]
        self.assertEqual([row["measurement"]["value"] for row in combined], list(range(30)))
        for citation, status in ((combined[0]["evidence_id"], "insufficient"),
                                 (last["records"][0]["evidence_id"], "insufficient"), ("missing", "withheld")):
            with self.subTest(citation=citation):
                _, check = await server.call_tool("verify_claim", {
                    **pair, "statement": "Example", "claim_kind": "reported_assay_observation",
                    "evidence_ids": [citation],
                })
                self.assertEqual(check["status"], status)
                self.assertEqual(check["verifier"], "ledger")
                self.assertFalse(check["publishable"])

    def test_report_discloses_truncation_even_without_a_draft_claim(self):
        rows = [dict(self.rows[0], result_id=str(i)) for i in range(25)]
        build_snapshot(self.db, [rows])
        drafter = Mock()
        drafter.draft.return_value = ClaimSet(claims=[])
        report = review(ReviewInput(compounds=["Example A"], protein="Target X", question="Which observations?"),
                        self.open(), drafter, UnavailableVerifier(), mode="test")
        self.assertEqual(len(report.evidence), 24)
        self.assertIn("24 of 25", report.gaps[0])

    def test_long_ambiguous_group_keeps_original_identifier(self):
        from evidence_review.diann import matrix_results

        group = ";".join(f"P{i:05}" for i in range(16))
        matrix = self.db.parent / "example.tsv"
        matrix.write_text(f"Protein.Group\tGenes\trun\n{group}\tA;B\t5\n")
        manifest = self.db.parent / "runs.csv"
        manifest.write_text("run,compound,condition,replicate\nrun,C,sample,1\n")
        rows = list(matrix_results(matrix, manifest))
        build_snapshot(self.db, [rows])
        label = rows[0]["protein"]
        self.assertLessEqual(len(label), 100)
        repo = self.open()
        record, = repo.search("C", label)
        self.assertEqual(record.measurement.result_id, group)
        self.assertIn(group, record.source_locator)
        self.assertEqual(repo.search("C", "A"), [])
