"""Reproducible paper examples. Only saved reviews use these scripted adapters."""

import argparse
from contextlib import ExitStack
from dataclasses import dataclass
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from .config import PACKAGE, public_repository
from .contracts import Claim, ClaimSet, ReviewInput, Verdict
from .repository import Evidence, EvidenceRepository
from .review import EvidenceCall, ReviewReport, review


QUESTIONS = {
    "stat6": ReviewInput(
        compounds=["AK-1690", "Pfizer patent series"], protein="STAT6",
        question="Does the AK-1690 crystal structure confirm where the Pfizer patent compounds bind STAT6?",
    ),
    "menin": ReviewInput(
        compounds=["M-1121", "VTP50469"], protein="Menin",
        question="When Menin leaves chromatin after treatment with M-1121 or VTP50469, does that prove degradation?",
    ),
    "erk": ReviewInput(
        compounds=["Afatinib", "Dasatinib"], protein="ERK",
        question="Do the cited assays support a direct ERK-binding claim for either compound?",
    ),
}


@dataclass(frozen=True)
class ExampleClaim:
    claim: Claim
    # An omitted verdict means the ledger itself should stop the claim.
    verdict: Verdict | None = None


def supported(reason: str) -> Verdict:
    return Verdict(status="supported", verifier="scripted demo", reason=reason)


def example_claims() -> list[ExampleClaim]:
    examples = [
        ExampleClaim(Claim(
            kind="direct_binding", compound="AK-1690", protein="STAT6",
            statement="The crystal structure shows AK-1690 bound to STAT6.",
            evidence_ids=["pdb-9big"],
        ), supported("The deposited structure identifies both the protein and the ligand.")),
        ExampleClaim(Claim(
            kind="reported_prediction", compound="AK-1690", protein="STAT6",
            statement="Ptarmigan-1 placed the AK-1690 peak at residue 566 in the STAT6 SH2 domain.",
            evidence_ids=["ptarmigan-ak1690"],
        ), supported("The authors used AK-1690 as a positive control for site prediction.")),
        ExampleClaim(Claim(
            kind="reported_prediction", compound="Pfizer patent series", protein="STAT6",
            statement="Ptarmigan-1 predicts a site in the SH2 domain for the top-ranked patent compounds.",
            evidence_ids=["ptarmigan-pfizer-sh2"],
        ), supported("Figure 6C averages the predictions for the top ten compounds.")),
        ExampleClaim(Claim(
            kind="direct_binding", compound="Pfizer patent series", protein="STAT6",
            statement="The screen confirms that the patent compounds bind directly to the STAT6 SH2 domain.",
            evidence_ids=["ptarmigan-pfizer-ranking", "ptarmigan-pfizer-sh2"],
        )),
    ]
    for compound in QUESTIONS["menin"].compounds:
        prefix = "regulome-" + compound.lower().replace("-", "")
        examples.append(ExampleClaim(Claim(
            kind="cellular_response", compound=compound, protein="Menin",
            statement=f"After {compound} treatment, Menin fell on chromatin and rose in the nucleoplasm.",
            evidence_ids=[f"{prefix}-chromatin", f"{prefix}-nucleoplasm"],
        ), supported("The two fractions in THP-1 cells changed in opposite directions, consistent with redistribution.")))
        examples.append(ExampleClaim(Claim(
            kind="cellular_response", compound=compound, protein="Menin",
            statement=f"The drop in chromatin-associated Menin proves that {compound} degraded it.",
            evidence_ids=[f"{prefix}-chromatin"],
        ), Verdict(
            status="insufficient", verifier="scripted demo",
            reason="The omitted nucleoplasmic measurement rose. These fractions cannot establish whole-cell loss.",
        )))
    for compound in QUESTIONS["erk"].compounds:
        prefix = f"decryptm-{compound.lower()}-erk"
        examples.append(ExampleClaim(Claim(
            kind="reported_assay_observation", compound=compound, protein="ERK",
            statement=f"The study reported no detectable ERK interaction for {compound} in its Kinobeads assay.",
            evidence_ids=[f"{prefix}-binding"],
        ), supported("The statement is limited to the reported Kinobeads result.")))
        examples.append(ExampleClaim(Claim(
            kind="direct_binding", compound=compound, protein="ERK",
            statement=f"{compound} directly binds ERK based on the cellular phosphoproteomics result.",
            evidence_ids=[f"{prefix}-cell"],
        )))
    return examples


EXAMPLES = example_claims()


class DemoDrafter:
    def draft(self, request: ReviewInput, call: EvidenceCall) -> ClaimSet:
        claims = []
        for compound in request.compounds:
            call("search_evidence", {"compound": compound, "protein": request.protein})
            matching = [item.claim for item in EXAMPLES
                        if item.claim.compound == compound and item.claim.protein == request.protein]
            for evidence_id in dict.fromkeys(key for claim in matching for key in claim.evidence_ids):
                call("get_source", {"evidence_id": evidence_id})
            claims.extend(matching)
        return ClaimSet(claims=claims)


class DemoVerifier:
    def assess(self, claim: Claim, cited: list[Evidence], context: list[Evidence]) -> Verdict:
        for example in EXAMPLES:
            if example.claim == claim and example.verdict:
                return example.verdict
        return Verdict(status="withheld", verifier="scripted demo", reason="Outside the saved example.")


def demo_report(example: str = "erk") -> ReviewReport:
    return _demo_report(example, public_repository())


def _demo_report(example: str, repository: EvidenceRepository) -> ReviewReport:
    return review(
        QUESTIONS[example], repository, DemoDrafter(), DemoVerifier(),
        mode="saved example · scripted verification",
    )


def saved_examples() -> dict:
    repository = public_repository()
    return {key: _demo_report(key, repository).model_dump(mode="json") for key in QUESTIONS}


def _publish(staged: Path, output: Path) -> None:
    if not output.exists():
        staged.replace(output)
        return

    # Publish the data before its consumers. Roll back only files this build replaces.
    with ExitStack() as rollback:
        for source in sorted(staged.iterdir(), key=lambda file: file.suffix != ".json"):
            target = output / source.name
            if target.is_symlink() or target.exists():
                backup = staged.parent / source.name
                shutil.copy2(target, backup, follow_symlinks=False)
                source.replace(target)
                rollback.callback(backup.replace, target)
            else:
                source.replace(target)
                rollback.callback(target.unlink)
        rollback.pop_all()


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the static, keyless comparison demo.")
    parser.add_argument("--output", type=Path, default=Path("dist"))
    output = parser.parse_args().output
    reports = saved_examples()
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        staged = shutil.copytree(PACKAGE / "web", Path(tmp) / "site")
        (staged / "examples.json").write_text(json.dumps(reports, indent=2), encoding="utf-8")
        (staged / "demo.json").write_text(json.dumps(reports["erk"], indent=2), encoding="utf-8")
        _publish(staged, output)


if __name__ == "__main__":
    main()
