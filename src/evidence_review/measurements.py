"""One tabular result and its acquisition context. Numeric data stays numeric in SQLite."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, model_validator


class Measurement(BaseModel):
    model_config = ConfigDict(frozen=True, str_strip_whitespace=True, str_min_length=1, extra="forbid")

    run_id: str
    assay: str
    origin: Literal["local", "reference", "synthetic"]
    sample: str
    condition: str
    replicate: str
    result_id: str
    stage: Literal["raw", "processed"]
    metric: str
    relation: Literal["=", "<", ">", "<=", ">="]
    value: FiniteFloat
    unit: str
    source_file: str
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    manifest_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    source_row: int = Field(ge=2)
    derived_from: tuple[str, ...] = ()

    @model_validator(mode="after")
    def check_lineage(self):
        if self.stage == "raw" and self.derived_from:
            raise ValueError("Only processed results may link to raw inputs.")
        if len(set(self.derived_from)) != len(self.derived_from):
            raise ValueError("Duplicate input result ID.")
        if self.metric == "Kd" and self.value <= 0:
            raise ValueError("Kd must be positive.")
        return self

    @property
    def evidence_type(self) -> str:
        # A raw instrument signal or a cellular readout cannot establish direct binding.
        if self.stage == "raw":
            return "raw_signal"
        if (self.assay == "binding" and self.metric == "Kd" and self.relation == "="
                and self.unit in {"M", "mM", "uM", "µM", "μM", "nM", "pM"}):
            return "binding"
        if self.assay == "DIA-NN":
            return "protein_abundance"
        return "processed_result"
