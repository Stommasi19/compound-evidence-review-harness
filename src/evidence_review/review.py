"""Record a review's evidence and gate each conclusion before publication."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from pydantic import BaseModel

from .contracts import Claim, ClaimSet, ReviewInput, Verdict, Verifier
from .repository import Evidence, EvidenceRepository

MAX_PAIR_RECORDS = 24
EvidenceCall = Callable[[str, dict], dict]


class DraftError(Exception):
    """The drafting service could not produce a valid claim set."""


class Drafter(Protocol):
    def draft(self, request: ReviewInput, call: EvidenceCall) -> ClaimSet:
        """Draft claims using evidence tools supplied by the review."""


@dataclass
class Ledger:
    repository: EvidenceRepository
    request: ReviewInput
    searches: list[dict] = field(default_factory=list)
    records: dict[str, Evidence] = field(default_factory=dict)
    pairs: dict[str, list[Evidence]] = field(default_factory=dict)
    truncated: set[str] = field(default_factory=set)

    def search(self, compound: str, protein: str, *, origin: str = "agent") -> dict:
        key = compound.strip().casefold()
        if key not in {item.casefold() for item in self.request.compounds} or (
            protein.strip().casefold() != self.request.protein.casefold()
        ):
            return {"error": "Search only for the compound and protein named in this review."}
        all_records = self.repository.search(compound, protein)
        records = all_records[:MAX_PAIR_RECORDS]
        self.pairs[key] = records
        if len(all_records) > len(records):
            self.truncated.add(key)
        self.records.update((record.evidence_id, record) for record in records)
        self.searches.append(
            {
                "compound": compound,
                "protein": protein,
                "origin": origin,
                "matched": len(all_records),
                "returned": [record.evidence_id for record in records],
            }
        )
        return {"records": [record.model_dump() for record in records], "matched": len(all_records)}

    def call(self, name: str, args: dict) -> dict:
        if name == "search_evidence" and all(isinstance(args.get(k), str) for k in ("compound", "protein")):
            return self.search(args["compound"], args["protein"])
        if name == "get_source" and isinstance(args.get("evidence_id"), str):
            record = self.records.get(args["evidence_id"])
            return {"record": record.model_dump()} if record else {"error": "Retrieve this ID with search first."}
        return {"error": "Unknown tool or invalid parameters."}


class ReviewReport(BaseModel):
    run_id: str | None = None
    request: ReviewInput
    dataset: str
    revision: str
    searches: list[dict]
    evidence: list[Evidence]
    decisions: list[dict]
    gaps: list[str]
    mode: str


def evaluate(claim: Claim, ledger: Ledger, verifier: Verifier) -> Verdict:
    compound = claim.compound.casefold()
    matching = ledger.pairs.get(compound, [])
    cited_ids = set(claim.evidence_ids)
    if claim.protein.casefold() != ledger.request.protein.casefold():
        return Verdict(status="withheld", reason="The claim changes the target of the review.", verifier="ledger")
    if compound not in ledger.pairs:
        return Verdict(status="insufficient", reason="This compound was not searched.", verifier="ledger")
    if not cited_ids.issubset({row.evidence_id for row in matching}):
        return Verdict(
            status="withheld", reason="A citation was not retrieved for this compound and target.", verifier="ledger"
        )
    if compound in ledger.truncated:
        return Verdict(
            status="insufficient", reason="The matching evidence exceeds this review's search limit.", verifier="ledger"
        )
    cited = [ledger.records[record_id] for record_id in dict.fromkeys(claim.evidence_ids)]
    if claim.kind == "direct_binding" and not any(row.assay_type == "binding" for row in cited):
        return Verdict(
            status="insufficient",
            reason="The cited records contain no binding assay for this claim.",
            verifier="ledger",
        )
    # Independently include every record found for the pair, including records
    # the drafting model chose to omit from the claim's own citations.
    return verifier.assess(claim, cited, matching)


def review(
    request: ReviewInput, repository: EvidenceRepository, drafter: Drafter, verifier: Verifier, *, mode: str
) -> ReviewReport:
    ledger = Ledger(repository, request)
    # Ensure that every requested pair is searched even if the model skips one.
    for compound in request.compounds:
        ledger.search(compound, request.protein, origin="harness")
    drafts = drafter.draft(request, ledger.call) if ledger.records else ClaimSet(claims=[])
    decisions = []
    for claim in drafts.claims:
        verdict = evaluate(claim, ledger, verifier)
        decisions.append({
            "claim": claim.model_dump(), "verdict": verdict.model_dump(), "publishable": verdict.publishable
        })
    gaps = [
        f"No records found for {name} / {request.protein} in this dataset."
        for name in request.compounds if not ledger.pairs[name.casefold()]
    ]
    return ReviewReport(
        request=request, dataset=repository.name, revision=repository.revision, searches=ledger.searches,
        evidence=list(ledger.records.values()), decisions=decisions, gaps=gaps, mode=mode,
    )
