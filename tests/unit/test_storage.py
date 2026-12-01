"""Unit tests for Slice 1: SQLite storage & isolated Steve-only store."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pytest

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
    SteveOnlyRecord,
    Universe,
)
from cb_pipeline.storage import SqliteSteveOnlyStore, SqliteStorage


def _sample_employer(ein: str = "123456789") -> Employer:
    return Employer(
        ein=ein,
        name="ACME BIOTECH INC",
        universe=Universe.A_HEALTH_FILER,
        geo="SoCal",
        city="SAN DIEGO",
        state="CA",
        zip_code="92121",
        naics="541714",
        phone="8585550100",
        source_date=date(2026, 11, 2),
    )


def test_employer_plan_and_carriers_roundtrip(tmp_path: Path) -> None:
    store = SqliteStorage(tmp_path / "main.db")
    emp = _sample_employer()
    store.upsert_employer(emp)
    assert store.get_employer("123456789") == emp

    contract = CarrierContract(
        ein="123456789",
        plan_number="501",
        form_year=2025,
        carrier_id="941340523",
        carrier_name="KAISER FOUNDATION HEALTH PLAN, INC.",
        is_health=True,
        is_stop_loss=False,
        persons_covered=180,
        policy_from_date=date(2025, 5, 1),
        policy_to_date=date(2026, 4, 30),
    )
    plan = Plan(
        ein="123456789",
        plan_number="501",
        form_year=2025,
        plan_year=2025,
        plan_name="ACME HEALTH PLAN",
        participants=180,
        plan_year_begin_date=date(2025, 5, 1),
        renewal_date=date(2027, 5, 1),
        renewal_date_status=RenewalDateStatus.KNOWN,
        signer_name="JANE DOE",
        signer_norm="JANE DOE",
        source_date=date(2026, 11, 2),
        carriers=(contract,),
    )
    store.upsert_plan(plan)
    plans = store.get_plans_for_employer("123456789")
    assert len(plans) == 1
    assert plans[0] == plan
    store.close()


def test_ledger_row_is_immutable(tmp_path: Path) -> None:
    store = SqliteStorage(tmp_path / "main.db")
    row = LedgerRow(
        id="lr-001",
        ein="123456789",
        source_type=SourceType.FORM_5500,
        url="https://www.askebsa.dol.gov/FOIA%20Files/2025/Latest/F_5500_2025_Latest.zip",
        fetched_at=datetime(2026, 11, 30, 12, 0, 0),
        max_age_days=400,
        exact_quote="PY2025 Form 5500 reports 180 active participants.",
        claim_type=ClaimType.NUMBER,
        form_year=2025,
    )
    store.append_ledger_row(row)
    # Re-appending identical row is idempotent
    store.append_ledger_row(row)
    assert store.get_ledger_row("lr-001") == row

    # Mutating an existing ledger row must raise
    mutated = LedgerRow(
        id="lr-001",
        ein="123456789",
        source_type=SourceType.FORM_5500,
        url=row.url,
        fetched_at=row.fetched_at,
        max_age_days=400,
        exact_quote="PY2025 Form 5500 reports 999 active participants.",
        claim_type=ClaimType.NUMBER,
        form_year=2025,
    )
    with pytest.raises(ValueError, match="Immutable ledger violation"):
        store.append_ledger_row(mutated)
    store.close()


def test_account_wide_opt_out_excludes_employer_and_all_contacts(tmp_path: Path) -> None:
    store = SqliteStorage(tmp_path / "main.db")
    store.upsert_employer(_sample_employer())
    store.upsert_contact(
        Contact(
            contact_id="c1",
            ein="123456789",
            name="Alice CFO",
            persona="finance",
            title="CFO",
            source="apollo",
            verified_date=date(2026, 11, 30),
            email="alice@acme.com",
            email_verified=True,
            ai_restricted=True,
        )
    )
    store.upsert_contact(
        Contact(
            contact_id="c2",
            ein="123456789",
            name="Bob HR",
            persona="hr",
            title="VP People",
            source="company_site",
            verified_date=date(2026, 11, 30),
        )
    )

    updated = store.mark_account_opted_out("123456789")
    assert updated == 2
    assert store.list_employers(include_excluded=False) == []
    contacts = store.get_contacts_for_employer("123456789")
    assert all(c.opted_out for c in contacts)
    store.close()


def test_signals_partners_touches_and_run_logs(tmp_path: Path) -> None:
    store = SqliteStorage(tmp_path / "main.db")
    sig = Signal(
        signal_id="sig-1",
        ein="123456789",
        signal_type="health_net_exit",
        summary="Health Net carrier listed on PY2025 Schedule A",
        observed_at=date(2026, 11, 30),
        ledger_row_id="lr-001",
    )
    store.upsert_signal(sig)
    assert store.get_signals_for_employer("123456789") == [sig]

    partner = ReferralPartner(
        partner_id="p-1",
        name="LOCAL CPA LLP",
        provider_ein="991112222",
        category="cpa",
        state="CA",
        employer_count=7,
        served_eins=("123456789", "223456789"),
        source="schedule_c_401k",
        source_date=date(2026, 11, 2),
    )
    store.upsert_partner(partner)
    assert store.list_partners(min_employers=5) == [partner]
    assert store.list_partners(min_employers=10) == []

    store.record_outreach_touch("123456789", date(2026, 11, 10))
    store.record_outreach_touch("123456789", date(2026, 11, 24))
    assert store.last_outreach_date("123456789") == date(2026, 11, 24)

    log = RunLogEntry(
        run_id="run-1",
        stage="ingest",
        started_at=datetime(2026, 11, 30, 7, 0),
        finished_at=datetime(2026, 11, 30, 7, 1),
        status="ok",
        rows_processed=42,
    )
    store.append_run_log(log)
    assert store.list_run_logs() == [log]
    store.close()


def test_steve_only_lives_in_physically_separate_database(tmp_path: Path) -> None:
    main_db = tmp_path / "main.db"
    steve_db = tmp_path / "steve_only.db"
    main = SqliteStorage(main_db)
    steve = SqliteSteveOnlyStore(steve_db)

    rec = SteveOnlyRecord(
        ein="123456789",
        plan_number="501",
        form_year=2025,
        broker_commission_amt=48000,
        broker_fees_amt=5000,
        commission_per_life=266.67,
        executive_disability_note="High-income biotech execs likely exceed group LTD cap",
    )
    steve.upsert_steve_only(rec)
    assert steve.get_steve_only("123456789") == [rec]

    # Verify main.db has no steve_only table at all
    tables = {
        r[0]
        for r in main._conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    assert "steve_only_records" not in tables
    main.close()
    steve.close()
