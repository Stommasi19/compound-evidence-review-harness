"""Append a completed review and its provenance to a local SQLite ledger."""

from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from uuid import uuid4

from .review import ReviewReport


class AuditStore:
    def __init__(self, path: Path):
        self.path = path

    def save(self, report: ReviewReport) -> ReviewReport:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path.touch(mode=0o600, exist_ok=True)
        saved = report.model_copy(update={"run_id": uuid4().hex})
        # One transaction records both the evidence and the verdicts so a
        # retrieved record cannot get detached from the decision that used it.
        with closing(sqlite3.connect(self.path)) as database, database:
            database.execute("""
                CREATE TABLE IF NOT EXISTS reviews (
                    run_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    dataset_revision TEXT NOT NULL,
                    report_json TEXT NOT NULL
                )
            """)
            database.execute(
                "INSERT INTO reviews VALUES (?, ?, ?, ?)",
                (saved.run_id, datetime.now(timezone.utc).isoformat(), saved.revision, saved.model_dump_json()),
            )
        return saved
