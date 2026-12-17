"""Record a review's evidence and gate each conclusion before publication."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from pydantic import BaseModel, Field

from .contracts import Claim, ClaimSet, ReviewInput, Verdict, Verifier
from .repository import Evidence, EvidenceRepository

MAX_PAIR_RECORDS = 24
EvidenceCall = Callable[[str, dict], dict]


class DraftError(Exception):
    """The drafting service could not produce a valid claim set."""


class Drafter(Protocol):
    def draft(self, request: ReviewInput, call: EvidenceCall) -> ClaimSet:
        """Draft claims using evidence tools supplied by the review."""


class ReviewStep(BaseModel):
    title: str
    detail: str
    evidence: list[Evidence] = Field(default_factory=list)


@dataclass
class Ledger:
    repository: EvidenceRepository
    request: ReviewInput
    searches: list[dict] = field(default_factory=list)
    records: dict[str, Evidence] = field(default_factory=dict)
    pairs: dict[str, list[Evidence]] = field(default_factory=dict)
    truncated: set[str] = field(default_factory=set)
    steps: list[ReviewStep] = field(default_factory=list)
    on_step: Callable[[ReviewStep], None] | None = None

    def record(self, title: str, detail: str, evidence: list[Evidence] | None = None) -> None:
        step = ReviewStep(title=title, detail=detail, evidence=evidence or [])
        self.steps.append(step)
        if self.on_step:
            self.on_step(step)

    def search(self, compound: str, protein: str, *, origin: str = "agent") -> dict:
        key = compound.strip().casefold()
        if key not in {item.casefold() for item in self.request.compounds} or (
            protein.strip().casefold() != self.request.protein.casefold()
        ):
            self.record("Tool call rejected", "The search was outside the compound and target scope of this review.")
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
        self.record(
            "Coverage check" if origin == "harness" else "Tool call · search_evidence",
            f"{compound} / {protein} · {len(records)} of {len(all_records)} matching observations returned",
            records,
        )
        return {"records": [record.model_dump() for record in records], "matched": len(all_records)}

    def call(self, name: str, args: dict) -> dict:
        if name == "search_evidence" and all(isinstance(args.get(k), str) for k in ("compound", "protein")):
            return self.search(args["compound"], args["protein"])
        if name == "get_source" and isinstance(args.get("evidence_id"), str):
            record = self.records.get(args["evidence_id"])
            self.record(
                "Tool call · get_source",
                record.source_locator if record else "The requested source ID was absent from the ledger.",
                [record] if record else [],
            )
            return {"record": record.model_dump()} if record else {"error": "Retrieve this ID with search first."}
        self.record("Tool call rejected", "The model requested an unknown tool or supplied invalid parameters.")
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
    steps: list[ReviewStep] = Field(default_factory=list)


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
            reason="The citations lack direct binding evidence for this compound and target.",
            verifier="ledger",
        )
    # Independently include every record found for the pair, including records
    # the drafting model chose to omit from the claim's own citations.
    return verifier.assess(claim, cited, matching)


def review(
    request: ReviewInput,
    repository: EvidenceRepository,
    drafter: Drafter,
    verifier: Verifier,
    *,
    mode: str,
    on_step: Callable[[ReviewStep], None] | None = None,
) -> ReviewReport:
    ledger = Ledger(repository, request, on_step=on_step)
    ledger.record("Question", request.question)
    # Ensure that every requested pair is searched even if the model skips one.
    for compound in request.compounds:
        ledger.search(compound, request.protein, origin="harness")
    drafts = drafter.draft(request, ledger.call) if ledger.records else ClaimSet(claims=[])
    decisions = []
    for claim in drafts.claims:
        cited = [ledger.records[evidence_id] for evidence_id in dict.fromkeys(claim.evidence_ids)
                 if evidence_id in ledger.records]
        ledger.record("Proposed claim", claim.statement, cited)
        verdict = evaluate(claim, ledger, verifier)
        context = [] if verdict.verifier == "ledger" else ledger.pairs[claim.compound.casefold()]
        label = "Supported in cited context" if verdict.publishable else f"Held · {verdict.status}"
        ledger.record(
            f"Verification · {label}",
            f"{claim.compound} · {verdict.verifier}. {verdict.reason}",
            context,
        )
        decisions.append({
            "claim": claim.model_dump(), "verdict": verdict.model_dump(), "publishable": verdict.publishable
        })
    gaps = [
        f"No records found for {name} / {request.protein} in this dataset."
        for name in request.compounds if not ledger.pairs[name.casefold()]
    ]
    return ReviewReport(
        request=request, dataset=repository.name, revision=repository.revision, searches=ledger.searches,
        evidence=list(ledger.records.values()), decisions=decisions, gaps=gaps, mode=mode, steps=ledger.steps,
    )
