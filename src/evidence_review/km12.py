"""Pinned public KM12 observations and descriptive comparisons for the signed-in recorder."""

import csv
import hashlib
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

from .assays import AssayRepository, build_snapshot
from .repository import Evidence, SqliteRepository

PANEL = Path(__file__).parent / "data" / "km12.csv"
DRUGS = ("JWJ-01-378", "CG-428")
TARGETS = ("NTRK1", "GSPT1")
MATRICES = {
    "lysate": "62edae9835ed8994b61c835e3799f537c95cfdca89e6140c3e8f59b0abc64705",
    "chromatin": "34f7ec01ac7d8e5ba4af9be3071aab9a863559d4ea95e62a1166c3a21649458f",
}
ARCHIVE = "https://ftp.pride.ebi.ac.uk/pride/data/archive/2026/04/PXD065035/"
QUERY = "EXT_ID:41908584 AND SRC:MED"


def _comparison(rows: list[Evidence], controls: list[Evidence], fraction: str) -> Evidence:
    """Keep the two same-row groups visible and withhold a ratio for incomplete triplicates."""
    if not rows or not controls:
        raise ValueError("Missing treatment or DMSO for a KM12 comparison.")
    sample = rows[0]
    readings = [r.measurement for r in rows + controls]
    if any(m.source_sha256 != MATRICES[fraction] or m.value <= 0 for m in readings):
        raise ValueError("Expected positive intensities from the pinned KM12 matrix.")
    if len({(m.source_sha256, m.source_row, m.result_id, m.unit) for m in readings}) != 1:
        raise ValueError("Comparison requires the same protein group, fraction and units.")

    def values(group: list[Evidence]) -> list[float | None]:
        by_rep = {r.measurement.replicate: r.measurement.value for r in group}
        if len(by_rep) != len(group) or not by_rep.keys() <= {"1", "2", "3"}:
            raise ValueError("Unexpected KM12 replicate labels.")
        return [by_rep.get(str(i)) for i in range(1, 4)]

    treated, vehicle = values(rows), values(controls)
    summary = f"Replicates 1–3 in matrix units. {sample.compound} {treated}, DMSO {vehicle}. "
    if None in treated or None in vehicle:
        summary += "Incomplete evidence. None denotes a missing value. No ratio calculated. Review the source run."
    elif any(max(group) / min(group) >= 10 for group in (treated, vehicle)):
        summary += ("Replicates span at least tenfold. All values retained. "
                    "Check run quality with a scientist before interpreting this fraction.")
    else:
        ratio = 100 * median(treated) / median(vehicle)
        summary += f"Median as a percentage of the DMSO median: {ratio:.1f}%. Descriptive comparison only."
    return Evidence(
        evidence_id=f"km12-{fraction}-{sample.compound}-{sample.protein}", compound=sample.compound,
        protein=sample.protein, assay_type="descriptive_comparison",
        assay_context=f"KM12 {fraction}, 2 h, 0.1 µM vs matched vehicle. PXD065035.",
        observation=summary, source_url=sample.source_url,
        source_locator=f"{readings[0].source_file} · row {readings[0].source_row} · treatment and DMSO runs 1–3",
    )


def _paper(drug: str) -> Evidence:
    observations = {
        "JWJ-01-378": "The authors reported no observed change in GSPT1 levels with JWJ-01-378 in KM12 cells.",
        "CG-428": "The authors reported GSPT1 degradation with CG-428 at some tested doses and times in KM12 cells.",
    }
    return Evidence(
        evidence_id=f"km12-fig4-{drug}", compound=drug, protein="GSPT1", assay_type="literature",
        observation=observations[drug],
        assay_context="Curated immunoblot summary. Separate assay. Does not establish a chromatin-specific effect.",
        source_url="https://pmc.ncbi.nlm.nih.gov/articles/PMC13019748/#fig4",
        source_locator="Kumar et al. (2026) · Fig. 4A–B · PMID 41908584",
    )


def km12_repository() -> SqliteRepository:
    """Use only bundled public rows. Computed and curated records also contribute to the revision."""
    with TemporaryDirectory() as tmp, PANEL.open(encoding="utf-8") as source:
        path = Path(tmp) / "km12.sqlite3"
        build_snapshot(path, [csv.DictReader(source)])
        repo = AssayRepository(path)
        try:
            groups = {(drug, target): repo.search(drug, target)
                      for drug in (*DRUGS, "DMSO") for target in TARGETS}
        finally:
            repo.close()

    records = [r for group in groups.values() for r in group]
    for drug in DRUGS:
        records.append(_paper(drug))
        for target in TARGETS:
            for fraction in MATRICES:
                filename = f"diann_report.pg_matrix_{fraction}.tsv"
                treated = [r for r in groups[drug, target] if r.measurement.source_file == filename]
                controls = [r for r in groups["DMSO", target] if r.measurement.source_file == filename]
                records.append(_comparison(treated, controls, fraction))
    content = "\n".join(row.model_dump_json() for row in records)
    return SqliteRepository(records, "KM12 · PXD065035 + Fig. 4", hashlib.sha256(content.encode()).hexdigest())
