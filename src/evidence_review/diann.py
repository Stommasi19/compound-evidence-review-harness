"""Normalize a DIA-NN protein-group matrix using explicit sample context."""

import argparse
import csv
import hashlib
import math
from pathlib import Path

from .repository import Evidence

MANIFEST_FIELDS = {"run", "compound", "condition", "replicate", "source_url"}


def import_matrix(matrix_path: Path, manifest_path: Path) -> list[Evidence]:
    with manifest_path.open(newline="", encoding="utf-8-sig") as source:
        reader = csv.DictReader(source)
        if not MANIFEST_FIELDS.issubset(reader.fieldnames or []):
            raise ValueError("The manifest requires run, compound, condition, replicate, and source_url.")
        samples = {}
        for line, row in enumerate(reader, start=2):
            sample = {name: (row.get(name) or "").strip() for name in MANIFEST_FIELDS}
            if not all(sample.values()) or sample["run"] in samples:
                raise ValueError(f"Manifest row {line} has missing fields or a duplicate run.")
            samples[sample["run"]] = sample
    if not samples:
        raise ValueError("Provide at least one sample in the manifest.")

    records = []
    with matrix_path.open(newline="", encoding="utf-8-sig") as source:
        reader = csv.DictReader(source, delimiter="\t")
        columns = reader.fieldnames or []
        if "Protein.Group" not in columns or len(set(columns)) != len(columns):
            raise ValueError("Provide a DIA-NN protein-group matrix with unique columns.")
        if missing := set(samples).difference(columns):
            raise ValueError(f"Manifest runs missing from matrix: {', '.join(sorted(missing))}.")
        for line, row in enumerate(reader, start=2):
            group = (row.get("Protein.Group") or "").strip()
            if not group or None in row:
                raise ValueError(f"Invalid protein-group matrix row {line}.")
            gene = (row.get("Genes") or "").strip()
            # Multi-gene protein groups remain groups. No abundance value is
            # attributed to an individual member of an ambiguous group.
            protein = gene if gene and ";" not in gene else group
            for run, sample in samples.items():
                raw_value = (row.get(run) or "").strip()
                if raw_value.casefold() in {"", "na", "nan", "null"}:
                    continue
                try:
                    abundance = float(raw_value)
                except ValueError as exc:
                    raise ValueError(f"Invalid abundance in matrix row {line}, run {run}.") from exc
                if not math.isfinite(abundance) or abundance < 0:
                    raise ValueError(f"Invalid abundance in matrix row {line}, run {run}.")
                if abundance == 0:
                    continue
                locator = f"{matrix_path.name}, row {line}, run {run}, protein group {group}"
                identity = f"{sample['source_url']}\n{locator}\n{sample['compound']}\n{sample['condition']}"
                records.append(Evidence(
                    evidence_id="diann-" + hashlib.sha256(identity.encode()).hexdigest()[:20],
                    compound=sample["compound"], protein=protein, assay_type="protein_abundance",
                    assay_context=f"DIA-NN; {sample['condition']}; replicate {sample['replicate']}; run {run}",
                    observation=f"Reported protein-group abundance in this run: {raw_value} (matrix units).",
                    source_url=sample["source_url"], source_locator=locator,
                ))
    if not records:
        raise ValueError("No measured abundance values were imported.")
    return records


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("matrix", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path, help="New evidence CSV to write")
    args = parser.parse_args()
    try:
        records = import_matrix(args.matrix, args.manifest)
        with args.output.open("x", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=[k for k, v in Evidence.model_fields.items() if v.is_required()])
            writer.writeheader()
            writer.writerows(record.model_dump() for record in records)
    except (ValueError, OSError) as exc:
        parser.exit(1, f"Import failed: {exc}\n")
    print(f"Imported {len(records)} observations to {args.output}.")


if __name__ == "__main__":
    main()
