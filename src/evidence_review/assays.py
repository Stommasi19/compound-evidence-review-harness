"""Build a local assay snapshot and expose its measurements through the evidence repository."""

import argparse
from contextlib import closing
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Lock

from .diann import matrix_results
from .measurements import Measurement
from .repository import Evidence, pair_key, target_labels

SCHEMA = """
CREATE TABLE runs (
    run_id TEXT PRIMARY KEY, assay TEXT NOT NULL, origin TEXT NOT NULL,
    source_file TEXT NOT NULL, source_sha256 TEXT NOT NULL, manifest_sha256 TEXT
);
CREATE TABLE measurements (
    evidence_id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs,
    result_id TEXT NOT NULL, sample TEXT NOT NULL, condition TEXT NOT NULL, replicate TEXT NOT NULL,
    compound TEXT NOT NULL, protein TEXT NOT NULL, stage TEXT NOT NULL,
    metric TEXT NOT NULL, relation TEXT NOT NULL, value REAL NOT NULL, unit TEXT NOT NULL,
    source_row INTEGER NOT NULL, source_url TEXT NOT NULL,
    UNIQUE(run_id, result_id)
);
CREATE TABLE inputs (
    processed TEXT REFERENCES measurements, raw TEXT REFERENCES measurements,
    PRIMARY KEY (processed, raw)
);
CREATE TABLE labels (
    compound_key TEXT, protein_key TEXT, evidence_id TEXT REFERENCES measurements,
    PRIMARY KEY (compound_key, protein_key, evidence_id)
);
CREATE TABLE snapshot (revision TEXT NOT NULL);
"""

# Never merge different constructs or silently convert units between assays.
COLUMNS = ("run_id", "assay", "origin", "sample", "condition", "replicate", "compound", "protein",
           "result_id", "stage", "metric", "relation", "value", "unit")
OPTIONAL = {"derived_from", "source_url"}


def read_table(path: Path):
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    table = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    fields = table.fieldnames or []
    if (len(fields) != len(set(fields)) or not set(COLUMNS).issubset(fields)
            or set(fields).difference(COLUMNS, OPTIONAL)):
        raise ValueError(f"Expected columns {', '.join(COLUMNS)} and optionally derived_from, source_url.")
    for line, row in enumerate(table, 2):
        if None in row or None in row.values():
            raise ValueError(f"{path.name} row {line} has the wrong number of fields.")
        parents = row.pop("derived_from", "").strip()
        yield dict(row, source_file=path.name, source_sha256=digest, source_row=line,
                   derived_from=parents.split("|") if parents else ())


def _id(m: Measurement, result: str) -> str:
    key = [m.source_sha256, m.manifest_sha256, m.run_id, result]
    return "exp-" + hashlib.sha256(json.dumps(key).encode()).hexdigest()[:24]


def _record(measurement: Measurement, compound: str, protein: str, url: str) -> Evidence:
    m = measurement
    return Evidence(
        evidence_id=_id(m, m.result_id),
        compound=compound, protein=protein, assay_type=m.evidence_type,
        observation=f"{m.metric} {m.relation} {m.value} {m.unit} ({m.stage})",
        assay_context=(f"{m.origin} · {m.assay} · run {m.run_id} · sample {m.sample} · "
                       f"{m.condition} · replicate {m.replicate}"),
        source_url=url or f"urn:sha256:{m.source_sha256}",
        source_locator=f"{m.source_file} · row {m.source_row} · result {m.result_id}",
        measurement=m,
    )


def _load(db: sqlite3.Connection, batches) -> int:
    """Validate every input, including links to raw rows that may appear later in the file."""
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript(SCHEMA)
    runs = {}
    links = []
    revision = hashlib.sha256(b"assays-v1")
    count = 0
    for batch in batches:
        before = count
        for result in batch:
            fields = dict(result)
            compound, protein = fields.pop("compound"), fields.pop("protein")
            url = fields.pop("source_url", "").strip()
            m = Measurement.model_validate(fields)
            run = (m.assay, m.origin, m.source_file, m.source_sha256, m.manifest_sha256)
            if m.run_id not in runs:
                runs[m.run_id] = run
                db.execute("INSERT INTO runs VALUES (?,?,?,?,?,?)", (m.run_id, *run))
            elif runs[m.run_id] != run:
                raise ValueError(f"Inconsistent assay, origin or file for run {m.run_id}.")
            refs = tuple(sorted(_id(m, result) for result in m.derived_from))
            row = _record(m.model_copy(update={"derived_from": refs}), compound, protein, url)
            if max(len(row.compound), len(row.protein)) > 100:
                raise ValueError("Compound and protein must fit the 100-character review limit.")
            db.execute("INSERT INTO measurements VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (row.evidence_id, m.run_id, m.result_id, m.sample, m.condition, m.replicate, row.compound,
                        row.protein, m.stage, m.metric, m.relation, m.value, m.unit, m.source_row, row.source_url))
            db.executemany("INSERT INTO labels VALUES (?,?,?)", [
                (*pair_key(row.compound, label), row.evidence_id) for label in target_labels(row.protein)
            ])
            links.extend((row.evidence_id, ref) for ref in refs)
            revision.update(row.model_dump_json().encode())
            count += 1
        if count == before:
            raise ValueError("An input has no measurements.")
    if not count:
        raise ValueError("Provide at least one assay export.")
    for processed, raw in links:
        valid = db.execute("""
            SELECT 1 FROM measurements p JOIN measurements r USING (run_id, compound, protein)
            WHERE p.evidence_id=? AND r.evidence_id=? AND r.stage='raw'
        """, (processed, raw)).fetchone()
        if not valid:
            raise ValueError("Each input must identify a raw result for the same run, compound and target.")
    db.executemany("INSERT INTO inputs VALUES (?,?)", links)
    db.execute("INSERT INTO snapshot VALUES (?)", (revision.hexdigest(),))
    return count


def build_snapshot(destination: Path, batches) -> int:
    """Publish a complete new file only. A failed build never replaces an existing dataset."""
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        path = Path(tmp) / "assays.sqlite3"
        path.touch(mode=0o600)
        with closing(sqlite3.connect(path)) as db, db:
            count = _load(db, batches)
        os.link(path, destination)
    return count


class AssayRepository:
    """A read-only, indexed SQLite snapshot. Only matching rows become Evidence objects."""

    def __init__(self, path: Path, name: str = "Experimental measurements"):
        self.name = name
        self._lock = Lock()
        self._db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        try:
            self._db.execute("PRAGMA query_only = ON")
            snapshot = self._db.execute("SELECT revision FROM snapshot").fetchone()
            if not snapshot:
                raise ValueError("Missing assay snapshot revision.")
            self.revision = snapshot[0]
            self.target_aliases = {}
            for compound, protein in self._db.execute(
                "SELECT DISTINCT compound, protein FROM measurements WHERE instr(protein, ' (') > 0"
            ):
                labels = target_labels(protein)
                for label in labels:
                    self.target_aliases.setdefault(pair_key(compound, label), set()).update(labels)
        except Exception:
            self.close()
            raise

    def close(self):
        self._db.close()

    def _select(self, clause: str, params: tuple) -> list[Evidence]:
        with self._lock:
            rows = self._db.execute("""
                SELECT m.*, r.assay, r.origin, r.source_file, r.source_sha256, r.manifest_sha256,
                       (SELECT group_concat(raw, '|') FROM inputs WHERE processed=m.evidence_id) AS parents
                FROM measurements m JOIN runs r USING (run_id)
            """ + clause, params).fetchall()
        records = []
        for row in rows:
            fields = dict(row)
            parents = fields.pop("parents")
            compound, protein = fields.pop("compound"), fields.pop("protein")
            url = fields.pop("source_url")
            evidence_id = fields.pop("evidence_id")
            m = Measurement(**fields, derived_from=sorted(parents.split("|")) if parents else ())
            record = _record(m, compound, protein, url)
            if record.evidence_id != evidence_id:
                raise ValueError("Invalid measurement identifier.")
            records.append(record)
        return records

    def search(self, compound: str, protein: str) -> list[Evidence]:
        return self._select("""
            JOIN labels USING (evidence_id) WHERE compound_key=? AND protein_key=?
            ORDER BY m.stage, m.run_id, m.result_id
        """, pair_key(compound, protein))

    def get(self, evidence_id: str) -> Evidence | None:
        rows = self._select("WHERE m.evidence_id=?", (evidence_id,))
        return rows[0] if rows else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="A new SQLite file")
    parser.add_argument("exports", nargs="*", type=Path, help="Tabular CSV exports")
    parser.add_argument("--diann", action="append", nargs=2, type=Path, default=[], metavar=("MATRIX", "MANIFEST"))
    args = parser.parse_args()
    try:
        batches = [read_table(path) for path in args.exports]
        batches.extend(matrix_results(matrix, manifest) for matrix, manifest in args.diann)
        count = build_snapshot(args.output, batches)
    except (OSError, sqlite3.Error, csv.Error, ValueError) as exc:
        parser.exit(1, f"Import failed. {exc}\n")
    print(f"Saved {count} measurements to {args.output}")


if __name__ == "__main__":
    main()
