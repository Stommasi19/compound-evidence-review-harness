"""One tabular result and its acquisition context. Numeric data stays numeric in SQLite."""

from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, field_validator, model_validator


def source_rows(reader, fields: list[str]):
    """Keep the first physical line of a record, even after blanks or quoted newlines."""
    line = reader.line_num + 1
    for values in reader:
        if values:
            if len(values) != len(fields):
                raise ValueError(f"Row {line} has the wrong number of fields.")
            yield line, dict(zip(fields, values))
        line = reader.line_num + 1


def reading_value(token: str) -> float:
    """Do not turn a nonzero instrument value into a measured or missing zero."""
    value = float(token)
    if value == 0:
        try:
            if not Decimal(token).is_zero():
                raise ValueError("Measurement is too small to represent as a float.")
        except InvalidOperation as exc:
            raise ValueError("Invalid decimal measurement.") from exc
    return value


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

    @field_validator("value", mode="before")
    @classmethod
    def parse_reading(cls, value):
        return reading_value(value) if isinstance(value, str) else value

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
