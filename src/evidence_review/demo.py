"""A labeled, repeatable replay of the public study's evidence check."""

import argparse
import shutil
from pathlib import Path

from .config import PACKAGE, public_repository
from .contracts import Claim, ClaimSet, ReviewInput, Verdict
from .repository import Evidence
from .review import EvidenceCall, ReviewReport, review


class DemoDrafter:
    def draft(self, request: ReviewInput, call: EvidenceCall) -> ClaimSet:
        claims = []
        for compound in request.compounds:
            result = call("search_evidence", {"compound": compound, "protein": request.protein})
            records = {record["assay_type"]: record for record in result["records"]}
            binding = records["binding"]
            cellular = records["phosphoproteomics"]
            call("get_source", {"evidence_id": binding["evidence_id"]})
            claims.extend([
                Claim(
                    kind="reported_assay_observation", compound=compound, protein=request.protein,
                    statement=f"The study reported no detectable ERK interaction for {compound} in its Kinobeads assay.",
                    evidence_ids=[binding["evidence_id"]],
                ),
                Claim(
                    kind="direct_binding", compound=compound, protein=request.protein,
                    statement=f"{compound} directly binds ERK based on the cellular phosphoproteomics result.",
                    evidence_ids=[cellular["evidence_id"]],
                ),
            ])
        return ClaimSet(claims=claims)


class DemoVerifier:
    def assess(self, claim: Claim, cited: list[Evidence], context: list[Evidence]) -> Verdict:
        # This adapter is specific to the fixed replay. It must never service a live review.
        if claim.kind == "reported_assay_observation" and any(
            row.assay_type == "binding" and "no interaction" in row.observation for row in cited
        ):
            return Verdict(
                status="supported", verifier="scripted demo",
                reason="This fixed example accurately describes the reported assay result.",
            )
        return Verdict(status="withheld", verifier="scripted demo", reason="Outside the fixed replay acceptance rule.")


def demo_report() -> ReviewReport:
    return review(
        ReviewInput(
            compounds=["Afatinib", "Dasatinib"], protein="ERK",
            question="Do the cited assays support a direct ERK-binding claim for either compound?",
        ),
        public_repository(), DemoDrafter(), DemoVerifier(), mode="saved example · scripted verification",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the static, keyless comparison demo.")
    parser.add_argument("--output", type=Path, default=Path("dist"))
    output = parser.parse_args().output
    shutil.copytree(PACKAGE / "web", output, dirs_exist_ok=True)
    (output / "demo.json").write_text(demo_report().model_dump_json(indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
