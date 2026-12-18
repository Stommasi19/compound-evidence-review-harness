"""Rebuild the public KM12 panel from the two original PRIDE matrices, without network access."""

import argparse
import csv
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory

from evidence_review.diann import matrix_results
from evidence_review.km12 import ARCHIVE, MATRICES, TARGETS


def select(matrix: Path, fraction: str):
    if hashlib.sha256(matrix.read_bytes()).hexdigest() != MATRICES[fraction]:
        raise ValueError(f"Unexpected PXD065035 file or revision for {matrix.name}.")
    with TemporaryDirectory() as tmp:
        manifest = Path(tmp) / "samples.csv"
        with manifest.open("w", newline="", encoding="utf-8") as output:
            writer = csv.writer(output, lineterminator="\n")
            writer.writerow(["run", "compound", "condition", "replicate", "origin", "source_url"])
            for code, drug in (("CG428_0-1uM", "CG-428"), ("JWJ378_0-1uM", "JWJ-01-378"), ("DMSO", "DMSO")):
                dose = "vehicle" if drug == "DMSO" else "0.1 uM"
                for rep in range(1, 4):
                    run = f"241220_{code}_2hr_{fraction.capitalize()}_REP{rep}.d"
                    writer.writerow([run, drug, f"KM12 {fraction} 2h {dose}", rep, "reference", ARCHIVE + matrix.name])
        for result in matrix_results(matrix, manifest):
            if result["protein"] in TARGETS:
                yield result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        rows = [row for f in MATRICES for row in select(args.directory / f"diann_report.pg_matrix_{f}.tsv", f)]
        if len(rows) != 35:
            raise ValueError("Expected 35 nonmissing observations.")
        with args.output.open("x", newline="", encoding="utf-8") as output:
            writer = csv.DictWriter(output, fieldnames=list(rows[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
    except (OSError, ValueError, csv.Error) as exc:
        parser.exit(1, f"Panel preparation failed. {exc}\n")


if __name__ == "__main__":
    main()
