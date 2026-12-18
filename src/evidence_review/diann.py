"""Normalize a DIA-NN protein-group matrix using explicit sample context."""

import argparse
import csv
import hashlib
import io
import math
from pathlib import Path

from .measurements import reading_value, source_rows
from .repository import Evidence

MANIFEST_FIELDS = {"run", "compound", "condition", "replicate", "source_url"}


def _cells(matrix: bytes, manifest: bytes, *, require_url: bool):
    required = MANIFEST_FIELDS if require_url else MANIFEST_FIELDS - {"source_url"}
    with io.StringIO(manifest.decode("utf-8-sig"), newline="") as source:
        reader = csv.reader(source, strict=True)
        fields = next(reader, [])
        if len(fields) != len(set(fields)) or not required.issubset(fields):
            raise ValueError("Expected unique manifest columns including " + ", ".join(sorted(required)))
        samples = {}
        for line, row in source_rows(reader, fields):
            sample = {name: (row.get(name) or "").strip() for name in MANIFEST_FIELDS}
            sample["origin"] = (row.get("origin") or "local").strip()
            if not all(sample[name] for name in required) or sample["run"] in samples:
                raise ValueError(f"Manifest row {line} has missing fields or a duplicate run.")
            samples[sample["run"]] = sample
    if not samples:
        raise ValueError("Provide at least one sample in the manifest.")

    with io.StringIO(matrix.decode("utf-8-sig"), newline="") as source:
        reader = csv.reader(source, delimiter="\t", strict=True)
        columns = next(reader, [])
        if "Protein.Group" not in columns or len(set(columns)) != len(columns):
            raise ValueError("Provide a DIA-NN protein-group matrix with unique columns.")
        if missing := set(samples).difference(columns):
            raise ValueError(f"Manifest runs missing from matrix: {', '.join(sorted(missing))}.")
        for line, row in source_rows(reader, columns):
            group = (row.get("Protein.Group") or "").strip()
            if not group:
                raise ValueError(f"Invalid protein-group matrix row {line}.")
            gene = (row.get("Genes") or "").strip()
            # Multi-gene protein groups remain groups. No abundance value is
            # attributed to an individual member of an ambiguous group.
            protein = gene if gene and ";" not in gene else group
            if len(protein) > 100:
                # The lookup label must fit a claim. Keep the full group in result_id and the locator.
                protein = "group-" + hashlib.sha256(group.encode()).hexdigest()
            for run, sample in samples.items():
                raw_value = (row.get(run) or "").strip()
                if raw_value.casefold() in {"", "na", "nan", "null"}:
                    continue
                try:
                    abundance = reading_value(raw_value)
                except ValueError as exc:
                    raise ValueError(f"Invalid abundance in matrix row {line}, run {run}.") from exc
                if not math.isfinite(abundance) or abundance < 0:
                    raise ValueError(f"Invalid abundance in matrix row {line}, run {run}.")
                if abundance == 0:
                    continue
                yield line, group, protein, run, sample, raw_value


def matrix_results(matrix_path: Path, manifest_path: Path, *, expected_sha256: str | None = None):
    """Yield processed abundance readings, keeping both source fingerprints and group identity."""
    matrix = matrix_path.read_bytes()
    manifest = manifest_path.read_bytes()
    digest = hashlib.sha256(matrix).hexdigest()
    if expected_sha256 is not None and digest != expected_sha256:
        raise ValueError(f"Unexpected matrix file or revision for {matrix_path.name}.")
    metadata = hashlib.sha256(manifest).hexdigest()
    for line, group, protein, run, sample, value in _cells(matrix, manifest, require_url=False):
        yield dict(
            run_id=run, assay="DIA-NN", origin=sample["origin"], sample=run, condition=sample["condition"],
            replicate=sample["replicate"], compound=sample["compound"], protein=protein, result_id=group,
            stage="processed", metric="protein-group abundance", relation="=", value=value, unit="matrix units",
            source_file=matrix_path.name, source_row=line, source_sha256=digest, manifest_sha256=metadata,
            source_url=sample["source_url"],
        )


def import_matrix(matrix_path: Path, manifest_path: Path) -> list[Evidence]:
    """Legacy CSV export, preserving existing identifiers and annotations."""
    records = []
    cells = _cells(matrix_path.read_bytes(), manifest_path.read_bytes(), require_url=True)
    for line, group, protein, run, sample, raw_value in cells:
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
    except (ValueError, OSError, csv.Error) as exc:
        parser.exit(1, f"Import failed: {exc}\n")
    print(f"Imported {len(records)} observations to {args.output}.")


if __name__ == "__main__":
    main()
