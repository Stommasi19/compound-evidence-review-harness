"""Provider-independent review inputs, claims, and verdicts."""

from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter, field_validator

from .repository import Evidence


Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
QUESTION = TypeAdapter(Question)


class ReviewInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    compounds: list[str] = Field(min_length=1, max_length=2)
    protein: str = Field(min_length=1, max_length=100)
    question: Question

    @field_validator("compounds")
    @classmethod
    def distinct_names(cls, values: list[str]) -> list[str]:
        compounds = [value.strip() for value in values]
        if any(not value or len(value) > 100 for value in compounds):
            raise ValueError("Supply compound names between 1 and 100 characters.")
        if len({value.casefold() for value in compounds}) != len(compounds):
            raise ValueError("Supply distinct compound names.")
        return compounds


class Claim(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    kind: Literal["direct_binding", "cellular_response", "reported_assay_observation", "reported_prediction"]
    compound: str = Field(min_length=1, max_length=100)
    protein: str = Field(min_length=1, max_length=100)
    statement: str = Field(min_length=1, max_length=600)
    evidence_ids: list[str] = Field(min_length=1, max_length=12)


class ClaimSet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claims: list[Claim] = Field(max_length=8)


class Verdict(BaseModel):
    status: Literal["supported", "insufficient", "withheld", "unavailable"]
    reason: str
    verifier: str
    probability: float | None = None
    fallback_from: str | None = None

    @property
    def publishable(self) -> bool:
        return self.status == "supported"


class Verifier(Protocol):
    def assess(self, claim: Claim, cited: list[Evidence], context: list[Evidence]) -> Verdict:
        """Judge whether the cited observations support the exact statement."""
