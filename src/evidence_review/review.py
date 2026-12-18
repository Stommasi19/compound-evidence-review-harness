"""Record a review's evidence and gate each conclusion before publication."""

from collections.abc import Callable
from typing import Protocol

from pydantic import BaseModel, Field

from .contracts import ClaimSet, ReviewInput, Verifier
from .ledger import MAX_PAIR_RECORDS, Ledger, ReviewStep, evaluate
from .repository import Evidence, EvidenceRepository

EvidenceCall = Callable[[str, dict], dict]


class DraftError(Exception):
    """The drafting service could not produce a valid claim set."""


class Drafter(Protocol):
    def draft(self, request: ReviewInput, call: EvidenceCall) -> ClaimSet:
        """Draft claims using evidence tools supplied by the review."""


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
    for name in request.compounds:
        ids = ledger.truncated.get(name.casefold())
        if ids:
            gaps.append(f"Showing {MAX_PAIR_RECORDS} of {len(ids)} observations for {name} / {request.protein}. "
                        "Verification requires a narrower dataset. Inspect remaining pages with search_evidence.")
    return ReviewReport(
        request=request, dataset=repository.name, revision=repository.revision, searches=ledger.searches,
        evidence=list(ledger.records.values()), decisions=decisions, gaps=gaps, mode=mode, steps=ledger.steps,
    )
