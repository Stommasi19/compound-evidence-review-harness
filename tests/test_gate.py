import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from evidence_review.audit import AuditStore
from evidence_review.contracts import Claim, ClaimSet, ReviewInput, Verdict
from evidence_review.review import Ledger, evaluate, review
from test_evidence import public_repository


REQUEST = ReviewInput(compounds=["Afatinib"], protein="ERK", question="Does afatinib bind ERK directly?")


def binding_claim(*ids: str) -> Claim:
    return Claim(
        kind="direct_binding", compound="Afatinib", protein="ERK",
        statement="Afatinib directly binds ERK.", evidence_ids=list(ids),
    )


class CapturingVerifier:
    def __init__(self):
        self.context = []

    def assess(self, claim, cited, context):
        self.context = context
        return Verdict(status="withheld", verifier="test", reason="The binding record reports no interaction.")


class FixedDrafter:
    def draft(self, request, call):
        call("search_evidence", {"compound": "Afatinib", "protein": "ERK"})
        return ClaimSet(claims=[binding_claim("decryptm-afatinib-erk-binding")])


class GateTests(unittest.TestCase):
    def test_citation_and_assay_checks_run_before_verifier(self):
        ledger = Ledger(public_repository(), REQUEST)
        ledger.search("Afatinib", "ERK")
        verifier = CapturingVerifier()
        for wrong_id in ("unknown", "decryptm-dasatinib-erk-binding"):
            self.assertFalse(evaluate(binding_claim(wrong_id), ledger, verifier).publishable)
        observation = evaluate(binding_claim("decryptm-afatinib-erk-cell"), ledger, verifier)
        self.assertEqual(observation.status, "insufficient")
        self.assertEqual(verifier.context, [])

    def test_verifier_receives_uncited_assays_in_the_same_context(self):
        verifier = CapturingVerifier()
        report = review(REQUEST, public_repository(), FixedDrafter(), verifier, mode="test")
        self.assertEqual({row.assay_type for row in verifier.context}, {"binding", "phosphoproteomics"})
        self.assertFalse(report.decisions[0]["publishable"])

    def test_patent_series_cannot_borrow_control_structure_or_use_prediction_as_binding(self):
        request = ReviewInput(
            compounds=["AK-1690", "Pfizer patent series"], protein="STAT6", question="Which has structural evidence?"
        )
        ledger = Ledger(public_repository(), request)
        for compound in request.compounds:
            ledger.search(compound, request.protein)
        verifier = CapturingVerifier()
        claim = Claim(
            kind="direct_binding", compound="Pfizer patent series", protein="STAT6",
            statement="The patent series binds STAT6 directly.", evidence_ids=["pdb-9big"],
        )
        self.assertEqual(evaluate(claim, ledger, verifier).status, "withheld")
        claim.evidence_ids = ["ptarmigan-pfizer-sh2", "ptarmigan-pfizer-ranking"]
        self.assertEqual(evaluate(claim, ledger, verifier).status, "insufficient")
        self.assertEqual(verifier.context, [])
