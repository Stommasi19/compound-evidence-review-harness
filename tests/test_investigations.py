from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock

from evidence_review.config import public_repository
from evidence_review.contracts import Verdict
from evidence_review.investigations import Challenge, Finding, Investigations, Revision, comparison
from evidence_review.demo import EXAMPLES
from evidence_review.repository import SqliteRepository


class InvestigationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "ledger.sqlite3"
        self.store = Investigations(self.path)
        self.repo = public_repository()
        self.rows = self.repo.search("Afatinib", "ERK")
        self.other = self.repo.search("Dasatinib", "ERK")
        self.verifier = Mock()
        self.verifier.assess.return_value = Verdict(status="withheld", reason="Conflicting assay.", verifier="test")
        self.decision = Challenge(selected=["C1"], flagged=["C2"],
                                  judgment="Disagree", reasoning="The assay has a detection limit.")
        claims = [item.claim for item in EXAMPLES if item.claim.protein == "ERK"]
        self.first = self.store.start(Revision(
            question="What do the ERK assays show?", assumptions=["Use the reported conditions."],
            dataset_revision=self.repo.revision, evidence={r.evidence_id: r for r in self.rows + self.other},
            findings={f"C{i}": Finding(
                claim=claim, verdict=Verdict(status="supported", verifier="test", reason="Original finding."),
                context_ids=[r.evidence_id for r in self.repo.search(claim.compound, claim.protein)],
            ) for i, claim in enumerate(claims, 1)},
        ))
        self.id = self.first.investigation_id

    def test_legacy_question_survives_reopen_and_recheck_but_cannot_start_a_new_review(self):
        question = "  " + "Q" * 501 + "  "
        # Older versions stored questions verbatim, including ones outside the current input limits.
        legacy = self.first.model_copy(update={"question": question})
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE investigation_revisions SET snapshot=? WHERE investigation_id=?",
                       (legacy.model_dump_json(), self.id))
        self.assertEqual(self.store.read(self.id).question, question)
        second = self.store.reassess(self.id, 1, self.decision, self.repo, self.verifier)
        self.assertEqual(second.question, question)
        with self.assertRaises(ValueError):
            self.store.start(legacy.model_copy(update={"investigation_id": "new"}))

    def test_one_recheck_preserves_both_judgments_and_prior_revision(self):
        self.store.reassess(self.id, 1, self.decision, self.repo, self.verifier)
        reopened = Investigations(self.path)
        second = reopened.read(self.id)
        self.assertEqual(reopened.read(self.id, 1), self.first)
        self.assertEqual(second.parent, 1)
        self.assertEqual(second.assumptions, self.first.assumptions)
        self.assertEqual(second.challenge, self.decision)
        self.assertEqual(second.verifier_calls, 1)
        self.verifier.assess.assert_called_once()
        self.assertEqual(self.verifier.assess.call_args.args[2], self.rows)
        self.assertEqual(second.findings["C1"].verdict.status, "withheld")
        self.assertEqual(second.findings["C2"].verdict, self.first.findings["C2"].verdict)
        self.assertTrue(second.findings["C2"].pending)
        for key in ("C3", "C4"):
            self.assertEqual(second.findings[key], self.first.findings[key])
        diff = comparison(self.first, second)
        for text in ("New evidence not reviewed", "The assay has a detection limit.", "Conflicting assay."):
            self.assertIn(text, diff)

    def test_bad_selection_or_stale_revision_does_not_spend_a_call(self):
        with self.assertRaises(ValueError):
            Challenge(selected=["C1", "C1"], judgment="Review", reasoning="Duplicate")
        with self.assertRaises(ValueError):
            self.store.reassess(self.id, 1, self.decision.model_copy(update={"selected": ["C9"]}),
                                self.repo, self.verifier)
        with self.assertRaises(ValueError):
            self.store.reassess(self.id, 2, self.decision, self.repo, self.verifier)
        self.verifier.assess.assert_not_called()
        self.assertEqual(self.store.read(self.id), self.first)

    def test_missing_evidence_and_failed_verifier_keep_the_rest(self):
        repo = SqliteRepository(self.other, "Partial", "partial")
        self.verifier.assess.side_effect = TimeoutError()
        decision = Challenge(selected=["C1", "C3"], judgment="Unsure", reasoning="Revisit both.")
        next_run = self.store.reassess(self.id, 1, decision, repo, self.verifier)
        self.assertEqual(next_run.verifier_calls, 1)
        self.assertEqual(next_run.findings["C3"].verdict.status, "unavailable")
        self.assertEqual(next_run.findings["C1"].verdict.verifier, "ledger")
        self.assertTrue(next_run.findings["C2"].pending)
        self.assertEqual(next_run.findings["C4"], self.first.findings["C4"])
        for key in ("C1", "C2", "C3"):
            self.assertTrue(next_run.findings[key].next_step)
        self.assertEqual(self.store.read(self.id, 1).evidence, self.first.evidence)

    def test_skipped_warning_persists_until_selected_and_ledger_rejection_is_free(self):
        self.store.reassess(self.id, 1, self.decision, self.repo, self.verifier)
        third = self.store.reassess(self.id, 2, Challenge(
            selected=["C3"], judgment="Check", reasoning="Another question.",
        ), self.repo, self.verifier)
        self.assertTrue(third.findings["C2"].pending)
        last = self.store.reassess(self.id, 3, Challenge(
            selected=["C2"], judgment="Check", reasoning="Is cellular evidence enough?",
        ), self.repo, self.verifier)
        self.assertFalse(last.findings["C2"].pending)
        self.assertEqual(last.findings["C2"].verdict.status, "insufficient")
        self.assertEqual(last.verifier_calls, 0)
