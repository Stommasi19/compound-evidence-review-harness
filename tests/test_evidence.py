from concurrent.futures import ThreadPoolExecutor
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from evidence_review.diann import import_matrix
from evidence_review.repository import Evidence, SqliteRepository


def public_repository():
    path = Path(__file__).parents[1] / "src/evidence_review/data/decryptm.csv"
    return SqliteRepository.from_csv(path, "Public example")


class EvidenceTests(unittest.TestCase):
    def test_concurrent_search_and_get_preserve_evidence(self):
        repository = public_repository()

        def check_records(compound):
            rows = repository.search(compound, "ERK")
            ids = [f"decryptm-{compound}-erk-binding", f"decryptm-{compound}-erk-cell"]
            self.assertEqual([row.evidence_id for row in rows], ids)
            self.assertEqual([repository.get(key) for key in ids], rows)

        with ThreadPoolExecutor(max_workers=6) as readers:
            list(readers.map(check_records, ["afatinib", "dasatinib"] * 60))

    def test_swapping_csv_changes_records_not_search_contract(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "other.csv"
            with path.open("w", newline="") as file:
                writer = csv.DictWriter(file, fieldnames=list(Evidence.model_fields))
                writer.writeheader()
                writer.writerow({
                    "evidence_id": "synthetic-1", "compound": "Afatinib", "protein": "ERK",
                    "assay_type": "binding", "assay_context": "Synthetic internal export",
                    "observation": "Synthetic example of a negative readout.",
                    "source_url": "https://example.com/assays", "source_locator": "row 1",
                })
            alternate = SqliteRepository.from_csv(path, "Synthetic lab export")
            self.assertEqual([row.evidence_id for row in alternate.search("afatinib", "ERK")], ["synthetic-1"])
            self.assertNotEqual(alternate.revision, public_repository().revision)

    def test_diann_import_preserves_sample_context_and_skips_missing_values(self):
        with TemporaryDirectory() as tmp:
            matrix = Path(tmp) / "matrix.tsv"
            manifest = Path(tmp) / "manifest.csv"
            matrix.write_text("Protein.Group\tGenes\tS1\tS2\nP1;P2\tERK1;ERK2\t121.5\t\n")
            manifest.write_text(
                "run,compound,condition,replicate,source_url\n"
                "S1,Demo compound,Treated,1,https://example.com/matrix\n"
                "S2,Demo compound,Treated,2,https://example.com/matrix\n"
            )
            records = import_matrix(matrix, manifest)
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0].protein, "P1;P2")
            self.assertEqual(records[0].assay_type, "protein_abundance")
            self.assertIn("run S1", records[0].source_locator)
