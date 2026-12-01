"""Physically separate SQLite store for Steve-only data (broker pay, executive angles).

SPEC-01 §9: 'Steve-only data lives in a table the drafting step never receives.
Cannot see beats was told not to use.'
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from cb_pipeline.domain.models import SteveOnlyRecord

STEVE_ONLY_SCHEMA = """
CREATE TABLE IF NOT EXISTS steve_only_records (
    ein TEXT NOT NULL,
    plan_number TEXT NOT NULL,
    form_year INTEGER NOT NULL,
    broker_commission_amt INTEGER NOT NULL,
    broker_fees_amt INTEGER NOT NULL,
    commission_per_life REAL,
    executive_disability_note TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (ein, plan_number, form_year)
);
CREATE INDEX IF NOT EXISTS idx_steve_only_ein ON steve_only_records(ein);
"""


class SqliteSteveOnlyStore:
    """Isolated SQLite store implementing SteveOnlyPort."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(STEVE_ONLY_SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def upsert_steve_only(self, record: SteveOnlyRecord) -> None:
        self._conn.execute(
            """
            INSERT INTO steve_only_records (
                ein, plan_number, form_year, broker_commission_amt,
                broker_fees_amt, commission_per_life, executive_disability_note
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(ein, plan_number, form_year) DO UPDATE SET
                broker_commission_amt=excluded.broker_commission_amt,
                broker_fees_amt=excluded.broker_fees_amt,
                commission_per_life=excluded.commission_per_life,
                executive_disability_note=excluded.executive_disability_note
            """,
            (
                record.ein,
                record.plan_number,
                record.form_year,
                record.broker_commission_amt,
                record.broker_fees_amt,
                record.commission_per_life,
                record.executive_disability_note,
            ),
        )
        self._conn.commit()

    def get_steve_only(self, ein: str) -> list[SteveOnlyRecord]:
        rows = self._conn.execute(
            "SELECT * FROM steve_only_records WHERE ein = ? ORDER BY form_year DESC, plan_number ASC",
            (ein,),
        ).fetchall()
        return [
            SteveOnlyRecord(
                ein=r["ein"],
                plan_number=r["plan_number"],
                form_year=r["form_year"],
                broker_commission_amt=r["broker_commission_amt"],
                broker_fees_amt=r["broker_fees_amt"],
                commission_per_life=r["commission_per_life"],
                executive_disability_note=r["executive_disability_note"],
            )
            for r in rows
        ]
