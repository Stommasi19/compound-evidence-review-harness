"""Local evidence import and the lookup contract shared by all entry points."""

import csv
import hashlib
import io
import re
import sqlite3
from pathlib import Path
from threading import Lock
from typing import Protocol
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .measurements import Measurement


class Evidence(BaseModel):
    model_config = ConfigDict(frozen=True, str_strip_whitespace=True, extra="forbid")

    evidence_id: str
    compound: str
    protein: str
    assay_type: str
    assay_context: str
    observation: str
    source_url: str
    source_locator: str

    measurement: Measurement | None = Field(default=None, exclude_if=lambda value: value is None)

    @field_validator("evidence_id", "compound", "protein", "assay_type", "assay_context",
                     "observation", "source_url", "source_locator")
    @classmethod
    def required(cls, value: str) -> str:
        if not value:
            raise ValueError("Evidence fields cannot be blank.")
        return value

    @field_validator("source_url")
    @classmethod
    def valid_source_url(cls, value: str) -> str:
        if re.fullmatch(r"urn:sha256:[0-9a-f]{64}", value):
            return value
        url = urlsplit(value)
        if url.scheme not in {"http", "https"} or not url.hostname:
            raise ValueError("Use HTTP(S) or a SHA-256 source URN.")
        return value


class EvidenceRepository(Protocol):
    name: str
    revision: str

    def search(self, compound: str, protein: str) -> list[Evidence]:
        """Return contextual records for the compound and target."""

    def get(self, evidence_id: str) -> Evidence | None:
        """Return the source record identified by the stable ID."""


def pair_key(compound: str, protein: str) -> tuple[str, str]:
    return compound.strip().casefold(), protein.strip().casefold()


def target_labels(value: str) -> set[str]:
    # Match whole labels and explicit parenthetical aliases. A family match is
    # never inferred from a member of that family.
    labels = {value.casefold()}
    head, separator, aliases = value.partition(" (")
    if separator and aliases.endswith(")"):
        labels.update({head.casefold(), aliases[:-1].casefold()})
    return labels


class SqliteRepository:
    """An isolated, read-only query store for one loaded dataset revision."""

    def __init__(self, records: list[Evidence], name: str, revision: str):
        self.name = name
        self.revision = revision
        self._lock = Lock()
        self._db = sqlite3.connect(":memory:", check_same_thread=False)
        self._db.executescript("""
            CREATE TABLE evidence (id TEXT PRIMARY KEY, record TEXT NOT NULL);
            CREATE TABLE labels (
                compound TEXT NOT NULL, protein TEXT NOT NULL, id TEXT NOT NULL,
                PRIMARY KEY (compound, protein, id)
            );
        """)
        # Keep explicit aliases available for passage lookups without another database read.
        self.target_aliases: dict[tuple[str, str], set[str]] = {}
        labels = []
        for record in records:
            compound = record.compound.casefold()
            names = target_labels(record.protein)
            for name in names:
                labels.append((compound, name, record.evidence_id))
                if len(names) > 1:
                    self.target_aliases.setdefault((compound, name), set()).update(names)
        with self._db:
            self._db.executemany(
                "INSERT INTO evidence VALUES (?, ?)",
                [(record.evidence_id, record.model_dump_json()) for record in records],
            )
            self._db.executemany(
                "INSERT INTO labels VALUES (?, ?, ?)",
                labels,
            )
        self._db.execute("PRAGMA query_only = ON")

    @classmethod
    def from_csv(cls, path: Path, name: str) -> "SqliteRepository":
        content = path.read_bytes()
        reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline=""))
        columns = [name for name, field in Evidence.model_fields.items() if field.is_required()]
        if not reader.fieldnames or sorted(reader.fieldnames) not in (sorted(columns), sorted(Evidence.model_fields)):
            raise ValueError(f"Expected CSV columns: {', '.join(columns)}.")
        records: dict[str, Evidence] = {}
        for line, row in enumerate(reader, start=2):
            if None in row:
                raise ValueError(f"Extra CSV field on line {line}.")
            if row.get("measurement") == "":
                del row["measurement"]
            try:
                record = Evidence.model_validate(row)
            except ValueError as exc:
                raise ValueError(f"Invalid evidence on CSV line {line}: {exc}") from exc
            if record.evidence_id in records:
                raise ValueError(f"Duplicate evidence ID on CSV line {line}: {record.evidence_id}.")
            records[record.evidence_id] = record
        if not records:
            raise ValueError("The evidence CSV contains no records.")
        return cls(list(records.values()), name, hashlib.sha256(content).hexdigest()[:16])

    def close(self) -> None:
        self._db.close()

    def search(self, compound: str, protein: str) -> list[Evidence]:
        with self._lock:
            rows = self._db.execute(
                """SELECT evidence.record FROM labels JOIN evidence USING (id)
                   WHERE compound = ? AND protein = ? ORDER BY id""",
                pair_key(compound, protein),
            ).fetchall()
        return [Evidence.model_validate_json(row[0]) for row in rows]

    def get(self, evidence_id: str) -> Evidence | None:
        with self._lock:
            row = self._db.execute("SELECT record FROM evidence WHERE id = ?", (evidence_id,)).fetchone()
        return Evidence.model_validate_json(row[0]) if row else None
