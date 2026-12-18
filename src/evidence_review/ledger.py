"""Collect retrieved records and enforce claim-level evidence requirements."""

from collections.abc import Callable
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from .contracts import Claim, ReviewInput, Verdict, Verifier
from .repository import Evidence, EvidenceRepository

MAX_PAIR_RECORDS = 24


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
    # Keep identifiers across pages for attribution without enlarging the verifier prompt.
    truncated: dict[str, set[str]] = field(default_factory=dict)
    steps: list[ReviewStep] = field(default_factory=list)
    on_step: Callable[[ReviewStep], None] | None = None
    verifier_calls: int = 0

    @classmethod
    def for_claim(cls, repository: EvidenceRepository, claim: Claim) -> "Ledger":
        """Build the same bounded context for live checks, replay and reassessment."""
        request = ReviewInput(compounds=[claim.compound], protein=claim.protein, question=claim.statement[:500])
        ledger = cls(repository, request)
        ledger.search(claim.compound, claim.protein)
        return ledger

    def record(self, title: str, detail: str, evidence: list[Evidence] | None = None) -> None:
        step = ReviewStep(title=title, detail=detail, evidence=evidence or [])
        self.steps.append(step)
        if self.on_step:
            self.on_step(step)

    def search(self, compound: str, protein: str, *, origin: str = "agent", offset: int = 0) -> dict:
        key = compound.strip().casefold()
        if key not in {item.casefold() for item in self.request.compounds} or (
            protein.strip().casefold() != self.request.protein.casefold()
        ):
            self.record("Tool call rejected", "The search was outside the compound and target scope of this review.")
            return {"error": "Search only for the compound and protein named in this review."}
        all_records = self.repository.search(compound, protein)
        records = all_records[offset:offset + MAX_PAIR_RECORDS]
        self.pairs[key] = records
        if len(all_records) > len(records):
            self.truncated[key] = {row.evidence_id for row in all_records}
        else:
            self.truncated.pop(key, None)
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
        result = {"records": [record.model_dump() for record in records], "matched": len(all_records)}
        if offset + len(records) < len(all_records):
            result["next_offset"] = offset + len(records)
        return result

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


def evaluate(claim: Claim, ledger: Ledger, verifier: Verifier) -> Verdict:
    compound = claim.compound.casefold()
    matching = ledger.pairs.get(compound, [])
    cited_ids = set(claim.evidence_ids)
    if claim.protein.casefold() != ledger.request.protein.casefold():
        return Verdict(status="withheld", reason="The claim changes the target of the review.", verifier="ledger")
    if compound not in ledger.pairs:
        return Verdict(status="insufficient", reason="This compound was not searched.", verifier="ledger")
    matching_ids = ledger.truncated.get(compound) or {row.evidence_id for row in matching}
    if not cited_ids.issubset(matching_ids):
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
    ledger.verifier_calls += 1
    return verifier.assess(claim, cited, matching)
