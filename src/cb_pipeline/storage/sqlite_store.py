"""SQLite implementation of StoragePort with immutable ledger_rows."""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime
from pathlib import Path

from cb_pipeline.domain.models import (
    CarrierContract,
    ClaimType,
    Contact,
    Employer,
    LedgerRow,
    Plan,
    ReferralPartner,
    RenewalDateStatus,
    RunLogEntry,
    Signal,
    SourceType,
    Universe,
)

SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS employers (
    ein TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    universe TEXT NOT NULL,
    geo TEXT NOT NULL,
    city TEXT NOT NULL,
    state TEXT NOT NULL,
    zip_code TEXT NOT NULL,
    naics TEXT NOT NULL,
    phone TEXT NOT NULL,
    source_date TEXT NOT NULL,
    domain TEXT NOT NULL DEFAULT '',
    size_basis TEXT NOT NULL DEFAULT '5500_participants',
    hubspot_id TEXT,
    do_not_contact INTEGER NOT NULL DEFAULT 0,
    is_client INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS plans (
    ein TEXT NOT NULL,
    plan_number TEXT NOT NULL,
    form_year INTEGER NOT NULL,
    plan_year INTEGER NOT NULL,
    plan_name TEXT NOT NULL,
    participants INTEGER,
    plan_year_begin_date TEXT,
    renewal_date TEXT,
    renewal_date_status TEXT NOT NULL,
    signer_name TEXT NOT NULL,
    signer_norm TEXT NOT NULL,
    source_date TEXT NOT NULL,
    is_health INTEGER NOT NULL DEFAULT 1,
    has_stop_loss INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (ein, plan_number, form_year)
);

CREATE TABLE IF NOT EXISTS carrier_contracts (
    ein TEXT NOT NULL,
    plan_number TEXT NOT NULL,
    form_year INTEGER NOT NULL,
    carrier_id TEXT NOT NULL,
    carrier_name TEXT NOT NULL,
    is_health INTEGER NOT NULL,
    is_stop_loss INTEGER NOT NULL,
    persons_covered INTEGER,
    policy_from_date TEXT,
    policy_to_date TEXT,
    PRIMARY KEY (ein, plan_number, form_year, carrier_id, carrier_name)
);

CREATE TABLE IF NOT EXISTS contacts (
    contact_id TEXT PRIMARY KEY,
    ein TEXT NOT NULL,
    name TEXT NOT NULL,
    persona TEXT NOT NULL,
    title TEXT NOT NULL,
    source TEXT NOT NULL,
    verified_date TEXT,
    email TEXT NOT NULL DEFAULT '',
    email_verified INTEGER NOT NULL DEFAULT 0,
    phone TEXT NOT NULL DEFAULT '',
    linkedin_url TEXT NOT NULL DEFAULT '',
    ai_restricted INTEGER NOT NULL DEFAULT 0,
    opted_out INTEGER NOT NULL DEFAULT 0,
    hubspot_id TEXT
);

CREATE TABLE IF NOT EXISTS ledger_rows (
    id TEXT PRIMARY KEY,
    ein TEXT NOT NULL,
    source_type TEXT NOT NULL,
    url TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    max_age_days INTEGER NOT NULL,
    exact_quote TEXT NOT NULL,
    claim_type TEXT NOT NULL,
    form_year INTEGER,
    is_primary_source INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS signals (
    signal_id TEXT PRIMARY KEY,
    ein TEXT NOT NULL,
    signal_type TEXT NOT NULL,
    summary TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    ledger_row_id TEXT NOT NULL,
    outreach_allowed INTEGER NOT NULL DEFAULT 1,
    confirmed INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS referral_partners (
    partner_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    provider_ein TEXT NOT NULL,
    category TEXT NOT NULL,
    state TEXT NOT NULL,
    employer_count INTEGER NOT NULL,
    served_eins_json TEXT NOT NULL,
    source TEXT NOT NULL,
    source_date TEXT NOT NULL,
    is_ca_attorney INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS outreach_touches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ein TEXT NOT NULL,
    touched_on TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS run_logs (
    run_id TEXT NOT NULL,
    stage TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    status TEXT NOT NULL,
    rows_processed INTEGER NOT NULL DEFAULT 0,
    verifier_cut_rate REAL NOT NULL DEFAULT 0.0,
    message TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (run_id, stage)
);

CREATE INDEX IF NOT EXISTS idx_plans_ein ON plans(ein);
CREATE INDEX IF NOT EXISTS idx_contacts_ein ON contacts(ein);
CREATE INDEX IF NOT EXISTS idx_ledger_ein ON ledger_rows(ein);
CREATE INDEX IF NOT EXISTS idx_signals_ein ON signals(ein);
CREATE INDEX IF NOT EXISTS idx_touches_ein ON outreach_touches(ein);
"""


def _d_str(val: date | None) -> str | None:
    return val.isoformat() if val is not None else None


def _parse_d(val: str | None) -> date | None:
    return date.fromisoformat(val) if val else None


class SqliteStorage:
    """SQLite operational store implementing StoragePort."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = str(db_path)
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA_SQL)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def upsert_employer(self, employer: Employer) -> None:
        self._conn.execute(
            """
            INSERT INTO employers (
                ein, name, universe, geo, city, state, zip_code, naics, phone,
                source_date, domain, size_basis, hubspot_id, do_not_contact, is_client
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(ein) DO UPDATE SET
                name=excluded.name,
                universe=excluded.universe,
                geo=excluded.geo,
                city=excluded.city,
                state=excluded.state,
                zip_code=excluded.zip_code,
                naics=excluded.naics,
                phone=excluded.phone,
                source_date=excluded.source_date,
                domain=CASE WHEN excluded.domain != '' THEN excluded.domain ELSE employers.domain END,
                size_basis=excluded.size_basis,
                hubspot_id=COALESCE(excluded.hubspot_id, employers.hubspot_id),
                do_not_contact=MAX(employers.do_not_contact, excluded.do_not_contact),
                is_client=MAX(employers.is_client, excluded.is_client)
            """,
            (
                employer.ein,
                employer.name,
                employer.universe.value,
                employer.geo,
                employer.city,
                employer.state,
                employer.zip_code,
                employer.naics,
                employer.phone,
                employer.source_date.isoformat(),
                employer.domain,
                employer.size_basis,
                employer.hubspot_id,
                int(employer.do_not_contact),
                int(employer.is_client),
            ),
        )
        self._conn.commit()

    def _row_to_employer(self, r: sqlite3.Row) -> Employer:
        return Employer(
            ein=r["ein"],
            name=r["name"],
            universe=Universe(r["universe"]),
            geo=r["geo"],
            city=r["city"],
            state=r["state"],
            zip_code=r["zip_code"],
            naics=r["naics"],
            phone=r["phone"],
            source_date=date.fromisoformat(r["source_date"]),
            domain=r["domain"],
            size_basis=r["size_basis"],
            hubspot_id=r["hubspot_id"],
            do_not_contact=bool(r["do_not_contact"]),
            is_client=bool(r["is_client"]),
        )

    def get_employer(self, ein: str) -> Employer | None:
        r = self._conn.execute("SELECT * FROM employers WHERE ein = ?", (ein,)).fetchone()
        return self._row_to_employer(r) if r else None

    def list_employers(self, *, include_excluded: bool = False) -> list[Employer]:
        sql = "SELECT * FROM employers"
        if not include_excluded:
            sql += " WHERE do_not_contact = 0 AND is_client = 0"
        sql += " ORDER BY ein"
        rows = self._conn.execute(sql).fetchall()
        return [self._row_to_employer(r) for r in rows]

    def upsert_plan(self, plan: Plan) -> None:
        self._conn.execute(
            """
            INSERT INTO plans (
                ein, plan_number, form_year, plan_year, plan_name, participants,
                plan_year_begin_date, renewal_date, renewal_date_status,
                signer_name, signer_norm, source_date, is_health, has_stop_loss
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(ein, plan_number, form_year) DO UPDATE SET
                plan_year=excluded.plan_year,
                plan_name=excluded.plan_name,
                participants=excluded.participants,
                plan_year_begin_date=excluded.plan_year_begin_date,
                renewal_date=excluded.renewal_date,
                renewal_date_status=excluded.renewal_date_status,
                signer_name=excluded.signer_name,
                signer_norm=excluded.signer_norm,
                source_date=excluded.source_date,
                is_health=excluded.is_health,
                has_stop_loss=excluded.has_stop_loss
            """,
            (
                plan.ein,
                plan.plan_number,
                plan.form_year,
                plan.plan_year,
                plan.plan_name,
                plan.participants,
                _d_str(plan.plan_year_begin_date),
                _d_str(plan.renewal_date),
                plan.renewal_date_status.value,
                plan.signer_name,
                plan.signer_norm,
                plan.source_date.isoformat(),
                int(plan.is_health),
                int(plan.has_stop_loss),
            ),
        )
        for c in plan.carriers:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO carrier_contracts (
                    ein, plan_number, form_year, carrier_id, carrier_name,
                    is_health, is_stop_loss, persons_covered, policy_from_date, policy_to_date
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    c.ein,
                    c.plan_number,
                    c.form_year,
                    c.carrier_id,
                    c.carrier_name,
                    int(c.is_health),
                    int(c.is_stop_loss),
                    c.persons_covered,
                    _d_str(c.policy_from_date),
                    _d_str(c.policy_to_date),
                ),
            )
        self._conn.commit()

    def get_plans_for_employer(self, ein: str) -> list[Plan]:
        p_rows = self._conn.execute(
            "SELECT * FROM plans WHERE ein = ? ORDER BY form_year DESC, plan_number ASC",
            (ein,),
        ).fetchall()
        out: list[Plan] = []
        for r in p_rows:
            c_rows = self._conn.execute(
                """
                SELECT * FROM carrier_contracts
                WHERE ein = ? AND plan_number = ? AND form_year = ?
                ORDER BY carrier_id, carrier_name
                """,
                (r["ein"], r["plan_number"], r["form_year"]),
            ).fetchall()
            carriers = tuple(
                CarrierContract(
                    ein=cr["ein"],
                    plan_number=cr["plan_number"],
                    form_year=cr["form_year"],
                    carrier_id=cr["carrier_id"],
                    carrier_name=cr["carrier_name"],
                    is_health=bool(cr["is_health"]),
                    is_stop_loss=bool(cr["is_stop_loss"]),
                    persons_covered=cr["persons_covered"],
                    policy_from_date=_parse_d(cr["policy_from_date"]),
                    policy_to_date=_parse_d(cr["policy_to_date"]),
                )
                for cr in c_rows
            )
            out.append(
                Plan(
                    ein=r["ein"],
                    plan_number=r["plan_number"],
                    form_year=r["form_year"],
                    plan_year=r["plan_year"],
                    plan_name=r["plan_name"],
                    participants=r["participants"],
                    plan_year_begin_date=_parse_d(r["plan_year_begin_date"]),
                    renewal_date=_parse_d(r["renewal_date"]),
                    renewal_date_status=RenewalDateStatus(r["renewal_date_status"]),
                    signer_name=r["signer_name"],
                    signer_norm=r["signer_norm"],
                    source_date=date.fromisoformat(r["source_date"]),
                    is_health=bool(r["is_health"]),
                    has_stop_loss=bool(r["has_stop_loss"]),
                    carriers=carriers,
                )
            )
        return out

    def upsert_contact(self, contact: Contact) -> None:
        self._conn.execute(
            """
            INSERT INTO contacts (
                contact_id, ein, name, persona, title, source, verified_date,
                email, email_verified, phone, linkedin_url, ai_restricted, opted_out, hubspot_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(contact_id) DO UPDATE SET
                name=excluded.name,
                persona=excluded.persona,
                title=excluded.title,
                source=excluded.source,
                verified_date=excluded.verified_date,
                email=excluded.email,
                email_verified=excluded.email_verified,
                phone=excluded.phone,
                linkedin_url=excluded.linkedin_url,
                ai_restricted=MAX(contacts.ai_restricted, excluded.ai_restricted),
                opted_out=MAX(contacts.opted_out, excluded.opted_out),
                hubspot_id=COALESCE(excluded.hubspot_id, contacts.hubspot_id)
            """,
            (
                contact.contact_id,
                contact.ein,
                contact.name,
                contact.persona,
                contact.title,
                contact.source,
                _d_str(contact.verified_date),
                contact.email,
                int(contact.email_verified),
                contact.phone,
                contact.linkedin_url,
                int(contact.ai_restricted),
                int(contact.opted_out),
                contact.hubspot_id,
            ),
        )
        self._conn.commit()

    def get_contacts_for_employer(self, ein: str) -> list[Contact]:
        rows = self._conn.execute(
            "SELECT * FROM contacts WHERE ein = ? ORDER BY persona, contact_id",
            (ein,),
        ).fetchall()
        return [
            Contact(
                contact_id=r["contact_id"],
                ein=r["ein"],
                name=r["name"],
                persona=r["persona"],
                title=r["title"],
                source=r["source"],
                verified_date=_parse_d(r["verified_date"]),
                email=r["email"],
                email_verified=bool(r["email_verified"]),
                phone=r["phone"],
                linkedin_url=r["linkedin_url"],
                ai_restricted=bool(r["ai_restricted"]),
                opted_out=bool(r["opted_out"]),
                hubspot_id=r["hubspot_id"],
            )
            for r in rows
        ]

    def mark_account_opted_out(self, ein: str) -> int:
        self._conn.execute("UPDATE employers SET do_not_contact = 1 WHERE ein = ?", (ein,))
        cur = self._conn.execute("UPDATE contacts SET opted_out = 1 WHERE ein = ?", (ein,))
        self._conn.commit()
        return cur.rowcount

    def append_ledger_row(self, row: LedgerRow) -> None:
        existing = self.get_ledger_row(row.id)
        if existing is not None:
            if existing != row:
                raise ValueError(f"Immutable ledger violation: cannot mutate existing row {row.id}")
            return
        self._conn.execute(
            """
            INSERT INTO ledger_rows (
                id, ein, source_type, url, fetched_at, max_age_days,
                exact_quote, claim_type, form_year, is_primary_source
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row.id,
                row.ein,
                row.source_type.value,
                row.url,
                row.fetched_at.isoformat(),
                row.max_age_days,
                row.exact_quote,
                row.claim_type.value,
                row.form_year,
                int(row.is_primary_source),
            ),
        )
        self._conn.commit()

    def _row_to_ledger(self, r: sqlite3.Row) -> LedgerRow:
        return LedgerRow(
            id=r["id"],
            ein=r["ein"],
            source_type=SourceType(r["source_type"]),
            url=r["url"],
            fetched_at=datetime.fromisoformat(r["fetched_at"]),
            max_age_days=r["max_age_days"],
            exact_quote=r["exact_quote"],
            claim_type=ClaimType(r["claim_type"]),
            form_year=r["form_year"],
            is_primary_source=bool(r["is_primary_source"]),
        )

    def get_ledger_row(self, row_id: str) -> LedgerRow | None:
        r = self._conn.execute("SELECT * FROM ledger_rows WHERE id = ?", (row_id,)).fetchone()
        return self._row_to_ledger(r) if r else None

    def get_ledger_rows_for_employer(self, ein: str) -> list[LedgerRow]:
        rows = self._conn.execute(
            "SELECT * FROM ledger_rows WHERE ein = ? ORDER BY fetched_at DESC, id ASC",
            (ein,),
        ).fetchall()
        return [self._row_to_ledger(r) for r in rows]

    def upsert_signal(self, signal: Signal) -> None:
        self._conn.execute(
            """
            INSERT INTO signals (
                signal_id, ein, signal_type, summary, observed_at,
                ledger_row_id, outreach_allowed, confirmed
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(signal_id) DO UPDATE SET
                summary=excluded.summary,
                observed_at=excluded.observed_at,
                ledger_row_id=excluded.ledger_row_id,
                outreach_allowed=excluded.outreach_allowed,
                confirmed=excluded.confirmed
            """,
            (
                signal.signal_id,
                signal.ein,
                signal.signal_type,
                signal.summary,
                signal.observed_at.isoformat(),
                signal.ledger_row_id,
                int(signal.outreach_allowed),
                int(signal.confirmed),
            ),
        )
        self._conn.commit()

    def get_signals_for_employer(self, ein: str) -> list[Signal]:
        rows = self._conn.execute(
            "SELECT * FROM signals WHERE ein = ? ORDER BY observed_at DESC, signal_id ASC",
            (ein,),
        ).fetchall()
        return [
            Signal(
                signal_id=r["signal_id"],
                ein=r["ein"],
                signal_type=r["signal_type"],
                summary=r["summary"],
                observed_at=date.fromisoformat(r["observed_at"]),
                ledger_row_id=r["ledger_row_id"],
                outreach_allowed=bool(r["outreach_allowed"]),
                confirmed=bool(r["confirmed"]),
            )
            for r in rows
        ]

    def upsert_partner(self, partner: ReferralPartner) -> None:
        self._conn.execute(
            """
            INSERT INTO referral_partners (
                partner_id, name, provider_ein, category, state, employer_count,
                served_eins_json, source, source_date, is_ca_attorney
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(partner_id) DO UPDATE SET
                name=excluded.name,
                category=excluded.category,
                state=excluded.state,
                employer_count=excluded.employer_count,
                served_eins_json=excluded.served_eins_json,
                source=excluded.source,
                source_date=excluded.source_date,
                is_ca_attorney=excluded.is_ca_attorney
            """,
            (
                partner.partner_id,
                partner.name,
                partner.provider_ein,
                partner.category,
                partner.state,
                partner.employer_count,
                json.dumps(list(partner.served_eins)),
                partner.source,
                partner.source_date.isoformat(),
                int(partner.is_ca_attorney),
            ),
        )
        self._conn.commit()

    def list_partners(self, *, min_employers: int = 1) -> list[ReferralPartner]:
        rows = self._conn.execute(
            """
            SELECT * FROM referral_partners
            WHERE employer_count >= ?
            ORDER BY employer_count DESC, name ASC
            """,
            (min_employers,),
        ).fetchall()
        return [
            ReferralPartner(
                partner_id=r["partner_id"],
                name=r["name"],
                provider_ein=r["provider_ein"],
                category=r["category"],
                state=r["state"],
                employer_count=r["employer_count"],
                served_eins=tuple(json.loads(r["served_eins_json"])),
                source=r["source"],
                source_date=date.fromisoformat(r["source_date"]),
                is_ca_attorney=bool(r["is_ca_attorney"]),
            )
            for r in rows
        ]

    def record_outreach_touch(self, ein: str, touched_on: date) -> None:
        self._conn.execute(
            "INSERT INTO outreach_touches (ein, touched_on) VALUES (?, ?)",
            (ein, touched_on.isoformat()),
        )
        self._conn.commit()

    def last_outreach_date(self, ein: str) -> date | None:
        r = self._conn.execute(
            "SELECT MAX(touched_on) AS last_dt FROM outreach_touches WHERE ein = ?",
            (ein,),
        ).fetchone()
        return _parse_d(r["last_dt"]) if r and r["last_dt"] else None

    def append_run_log(self, entry: RunLogEntry) -> None:
        self._conn.execute(
            """
            INSERT OR REPLACE INTO run_logs (
                run_id, stage, started_at, finished_at, status,
                rows_processed, verifier_cut_rate, message
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                entry.run_id,
                entry.stage,
                entry.started_at.isoformat(),
                entry.finished_at.isoformat(),
                entry.status,
                entry.rows_processed,
                entry.verifier_cut_rate,
                entry.message,
            ),
        )
        self._conn.commit()

    def list_run_logs(self, limit: int = 20) -> list[RunLogEntry]:
        rows = self._conn.execute(
            "SELECT * FROM run_logs ORDER BY started_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [
            RunLogEntry(
                run_id=r["run_id"],
                stage=r["stage"],
                started_at=datetime.fromisoformat(r["started_at"]),
                finished_at=datetime.fromisoformat(r["finished_at"]),
                status=r["status"],
                rows_processed=r["rows_processed"],
                verifier_cut_rate=float(r["verifier_cut_rate"]),
                message=r["message"],
            )
            for r in rows
        ]
