"""Append-only investigation snapshots. A dataset revision and a human review revision are distinct."""

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .contracts import QUESTION, Claim, Verdict, Verifier
from .ledger import Ledger, evaluate
from .repository import Evidence, EvidenceRepository


class Challenge(BaseModel):
    """The scientist selects checks. Flagging other findings never runs their verifier."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    judgment: str = Field(min_length=1, max_length=600)
    reasoning: str = Field(min_length=1, max_length=1500)
    selected: list[str] = Field(min_length=1)
    flagged: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique_findings(self):
        ids = self.selected + self.flagged
        if len(set(ids)) != len(ids):
            raise ValueError("Select or flag each finding only once.")
        return self


class Finding(BaseModel):
    claim: Claim
    verdict: Verdict
    context_ids: list[str]
    checked_in: int = 1
    pending: bool = False

    @property
    def next_step(self) -> str | None:
        if self.pending:
            return "New evidence not reviewed. Select this finding to reassess it."
        if self.verdict.status == "unavailable":
            return "Check verifier access and retry this finding."
        if self.verdict.status == "withheld":
            return "Compare the claim with its cited observations and check the compound and target."
        if self.verdict.status == "insufficient":
            if self.claim.kind == "direct_binding":
                return "Look for a direct binding measurement for this compound and target."
            return "Find a source that addresses the missing observation or narrow the claim."
        return None


class Revision(BaseModel):
    investigation_id: str = Field(default_factory=lambda: uuid4().hex)
    number: int = Field(default=1, ge=1)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    question: str  # Historical revisions retain the exact text accepted when they were saved.
    assumptions: list[str] = Field(default_factory=list)
    dataset: Literal["public", "bindingdb", "km12"] = "public"
    dataset_revision: str
    evidence: dict[str, Evidence]
    findings: dict[str, Finding]
    literature_calls: list[dict] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    challenge: Challenge | None = None
    verifier_calls: int = 0

    @property
    def parent(self) -> int | None:
        return self.number - 1 if self.number > 1 else None


class Investigations:
    """Store each revision in a single insert. The previous revision is never rewritten."""

    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if not path.exists():
            path.touch(mode=0o600)
        with closing(sqlite3.connect(path)) as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS investigation_revisions (
                    investigation_id TEXT NOT NULL,
                    number INTEGER NOT NULL,
                    snapshot TEXT NOT NULL,
                    PRIMARY KEY (investigation_id, number)
                )
            """)

    def _append(self, revision: Revision) -> Revision:
        # Two scientists may have reviewed the same parent. Only one can append its successor.
        try:
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute("INSERT INTO investigation_revisions VALUES (?, ?, ?)",
                           (revision.investigation_id, revision.number, revision.model_dump_json()))
        except sqlite3.IntegrityError as exc:
            raise ValueError("Revision already exists. Review the latest revision first.") from exc
        return revision

    def start(self, initial: Revision) -> Revision:
        if initial.number != 1 or initial.challenge is not None:
            raise ValueError("Start with the original review.")
        question = QUESTION.validate_python(initial.question)
        return self._append(initial.model_copy(update={"question": question}))

    def read(self, investigation_id: str, number: int | None = None) -> Revision:
        """Read the latest revision, or an exact revision when given a number."""
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("""
                SELECT snapshot FROM investigation_revisions
                WHERE investigation_id = ? AND (? IS NULL OR number = ?)
                ORDER BY number DESC LIMIT 1
            """, (investigation_id, number, number)).fetchone()
        if row is None:
            raise ValueError("Unknown investigation or revision.")
        return Revision.model_validate_json(row[0])

    def reassess(
        self, investigation_id: str, base: int, challenge: Challenge,
        repository: EvidenceRepository, verifier: Verifier,
    ) -> Revision:
        """Revisit selected claims only, preserving the old verdict for skipped findings."""
        previous = self.read(investigation_id)
        if previous.number != base:
            raise ValueError("The investigation changed. Review the latest revision first.")
        unknown = set(challenge.selected + challenge.flagged) - previous.findings.keys()
        if unknown:
            raise ValueError(f"Unknown finding IDs: {', '.join(sorted(unknown))}")

        current = Revision(
            investigation_id=investigation_id, number=base + 1, question=previous.question,
            assumptions=previous.assumptions, dataset=previous.dataset, dataset_revision=repository.revision,
            evidence=previous.evidence, findings=previous.findings, gaps=previous.gaps,
            challenge=challenge, literature_calls=previous.literature_calls,
        )
        for key, old in previous.findings.items():
            claim = old.claim
            if key not in challenge.selected and previous.dataset_revision == repository.revision:
                if key in challenge.flagged:
                    current.findings[key] = old.model_copy(update={"pending": True})
                continue

            ledger = Ledger.for_claim(repository, claim)
            current.evidence.update(ledger.records)
            if not ledger.records:
                message = f"No matching records for {claim.compound} / {claim.protein}. Check the source or labels."
                if message not in current.gaps:
                    current.gaps.append(message)
            if key not in challenge.selected:
                # Refresh local context without making a model call for an unselected claim.
                before = {i: previous.evidence[i] for i in old.context_ids}
                if before != ledger.records or ledger.truncated or key in challenge.flagged:
                    current.findings[key] = old.model_copy(update={"pending": True})
                continue

            try:
                verdict = evaluate(claim, ledger, verifier)
            except (OSError, RuntimeError, ValueError):
                verdict = Verdict(status="unavailable", verifier="unavailable",
                                  reason="The verifier could not complete this check.")
            current.verifier_calls += ledger.verifier_calls
            current.findings[key] = Finding(
                claim=claim, verdict=verdict, checked_in=current.number, context_ids=list(ledger.records),
            )
        return self._append(current)


def comparison(before: Revision, after: Revision) -> str:
    """Compare immutable findings by ID, including checks that returned the same verdict."""
    if before.investigation_id != after.investigation_id or before.number >= after.number:
        raise ValueError("Compare two ordered revisions of the same investigation.")
    lines = [f"{after.investigation_id} · revision {before.number} → {after.number}", before.question]
    for key, old in before.findings.items():
        new = after.findings[key]
        action = "rechecked" if new.checked_in > before.number else "carried forward"
        lines.append(f"\n{key} · {action} · {old.verdict.status} → {new.verdict.status}")
        lines.append(new.claim.statement)
        if new.checked_in > before.number:
            lines.append(f"Earlier assessment · {old.verdict.reason}")
        lines.append(f"{new.verdict.verifier} · {new.verdict.reason}")
        if new.next_step:
            lines.append(new.next_step)
    if after.challenge:
        note = after.challenge
        lines.append(f"\nScientist on {', '.join(note.selected)} · {note.judgment}\n{note.reasoning}")
    lines.append(f"Verifier calls in revision {after.number} · {after.verifier_calls}")
    return "\n".join(lines)
