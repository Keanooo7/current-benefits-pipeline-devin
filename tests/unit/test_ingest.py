"""Unit tests for Slice 2: DOL ingestion invariants (dol-data-engineer skill)."""

from __future__ import annotations

import csv
import io
import zipfile
from datetime import date
from pathlib import Path

from cb_pipeline.domain.models import RenewalDateStatus, Universe
from cb_pipeline.ingest import (
    coalesce_signer,
    ingest_401k_partners,
    ingest_universe_a,
    ingest_universe_b,
    normalize_signer_name,
)
from cb_pipeline.storage import SqliteSteveOnlyStore, SqliteStorage


def _make_zip(path: Path, csv_name: str, fieldnames: list[str], rows: list[dict[str, str]]) -> Path:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fieldnames)
    w.writeheader()
    w.writerows(rows)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(csv_name, buf.getvalue())
    return path


def test_coalesce_signer_reads_manual_signature_columns() -> None:
    row = {
        "SPONS_SIGNED_NAME": "",
        "SPONS_MANUAL_SIGNED_NAME": "",
        "ADMIN_SIGNED_NAME": "",
        "ADMIN_MANUAL_SIGNED_NAME": "KENNETH B. TILLOU, CPA",
    }
    assert coalesce_signer(row) == "KENNETH B. TILLOU, CPA"
    assert normalize_signer_name("KENNETH B. TILLOU, CPA") == "KENNETH TILLOU"
    assert normalize_signer_name("Kenneth Tillou") == "KENNETH TILLOU"


def test_universe_a_filters_union_trusts_normalizes_carriers_and_isolates_steve_only(tmp_path: Path) -> None:
    f5500_cols = [
        "ACK_ID", "SPONS_DFE_EIN", "SPONS_DFE_PN", "SPONSOR_DFE_NAME", "PLAN_NAME",
        "SPONS_DFE_MAIL_US_CITY", "SPONS_DFE_MAIL_US_STATE", "SPONS_DFE_MAIL_US_ZIP",
        "SPONS_DFE_PHONE_NUM", "BUSINESS_CODE", "TYPE_WELFARE_BNFT_CODE",
        "TYPE_PLAN_ENTITY_CD", "COLLECTIVE_BARGAIN_IND", "TOT_ACTIVE_PARTCP_CNT",
        "FORM_PLAN_YEAR_BEGIN_DATE", "SPONS_SIGNED_NAME", "ADMIN_MANUAL_SIGNED_NAME",
    ]
    f5500_zip = _make_zip(
        tmp_path / "f5500.zip",
        "f_5500_2025_latest.csv",
        f5500_cols,
        [
            # Valid SoCal single-employer health plan with manual signer only
            {
                "ACK_ID": "ACK1", "SPONS_DFE_EIN": "111111111", "SPONS_DFE_PN": "501",
                "SPONSOR_DFE_NAME": "PACIFIC BIOTECH INC", "PLAN_NAME": "GROUP HEALTH",
                "SPONS_DFE_MAIL_US_CITY": "SAN DIEGO", "SPONS_DFE_MAIL_US_STATE": "CA",
                "SPONS_DFE_MAIL_US_ZIP": "92121", "SPONS_DFE_PHONE_NUM": "8585550199",
                "BUSINESS_CODE": "541714", "TYPE_WELFARE_BNFT_CODE": "4A4D",
                "TYPE_PLAN_ENTITY_CD": "2", "COLLECTIVE_BARGAIN_IND": "0",
                "TOT_ACTIVE_PARTCP_CNT": "185", "FORM_PLAN_YEAR_BEGIN_DATE": "2025-05-01",
                "SPONS_SIGNED_NAME": "", "ADMIN_MANUAL_SIGNED_NAME": "JANE SMITH",
            },
            # Multiemployer union trust -> MUST be excluded!
            {
                "ACK_ID": "ACK2", "SPONS_DFE_EIN": "222222222", "SPONS_DFE_PN": "501",
                "SPONSOR_DFE_NAME": "BOARD OF TRUSTEES BRICK MASONS", "PLAN_NAME": "TRUST",
                "SPONS_DFE_MAIL_US_CITY": "WEST COVINA", "SPONS_DFE_MAIL_US_STATE": "CA",
                "SPONS_DFE_MAIL_US_ZIP": "91790", "SPONS_DFE_PHONE_NUM": "6265550100",
                "BUSINESS_CODE": "238900", "TYPE_WELFARE_BNFT_CODE": "4A",
                "TYPE_PLAN_ENTITY_CD": "1", "COLLECTIVE_BARGAIN_IND": "1",
                "TOT_ACTIVE_PARTCP_CNT": "450", "FORM_PLAN_YEAR_BEGIN_DATE": "2025-05-01",
                "SPONS_SIGNED_NAME": "TRUSTEE", "ADMIN_MANUAL_SIGNED_NAME": "",
            },
        ],
    )
    scha_cols = [
        "ACK_ID", "INS_CARRIER_NAME", "INS_CARRIER_EIN", "INS_CARRIER_NAIC_CODE",
        "WLFR_BNFT_HEALTH_IND", "WLFR_BNFT_STOP_LOSS_IND", "INS_PRSN_COVERED_EOY_CNT",
        "INS_POLICY_FROM_DATE", "INS_POLICY_TO_DATE", "INS_BROKER_COMM_TOT_AMT", "INS_BROKER_FEES_TOT_AMT",
    ]
    scha_zip = _make_zip(
        tmp_path / "scha.zip",
        "f_sch_a_2025_latest.csv",
        scha_cols,
        [
            {
                "ACK_ID": "ACK1", "INS_CARRIER_NAME": "HEALTH NET OF CALIFORNIA",
                "INS_CARRIER_EIN": "954402957", "INS_CARRIER_NAIC_CODE": "95206",
                "WLFR_BNFT_HEALTH_IND": "1", "WLFR_BNFT_STOP_LOSS_IND": "0",
                "INS_PRSN_COVERED_EOY_CNT": "185", "INS_POLICY_FROM_DATE": "2025-05-01",
                "INS_POLICY_TO_DATE": "2026-04-30", "INS_BROKER_COMM_TOT_AMT": "42000",
                "INS_BROKER_FEES_TOT_AMT": "3000",
            },
        ],
    )

    store = SqliteStorage(tmp_path / "main.db")
    steve = SqliteSteveOnlyStore(tmp_path / "steve.db")
    n = ingest_universe_a(
        f5500_zip, scha_zip, form_year=2025, storage=store, steve_only=steve,
        as_of=date(2026, 11, 30), source_date=date(2026, 11, 2),
    )
    assert n == 1
    assert store.get_employer("222222222") is None  # union trust excluded
    plans = store.get_plans_for_employer("111111111")
    assert len(plans) == 1
    assert plans[0].signer_name == "JANE SMITH"
    assert plans[0].renewal_date == date(2027, 5, 1)
    assert plans[0].renewal_date_status == RenewalDateStatus.KNOWN
    assert plans[0].carriers[0].carrier_id == "EIN:954402957"

    # Health Net signal emitted
    sigs = store.get_signals_for_employer("111111111")
    assert any(s.signal_type == "health_net_exit" for s in sigs)

    # Steve-only broker pay isolated in steve.db
    so = steve.get_steve_only("111111111")
    assert len(so) == 1
    assert so[0].broker_commission_amt == 42000
    assert so[0].broker_fees_amt == 3000
    store.close()
    steve.close()


def test_universe_b_deduplicates_against_universe_a_and_keeps_renewal_unknown(tmp_path: Path) -> None:
    sf_cols = [
        "SF_SPONS_EIN", "SF_PLAN_NUM", "SF_SPONSOR_NAME", "SF_PLAN_NAME",
        "SF_SPONS_US_CITY", "SF_SPONS_US_STATE", "SF_SPONS_US_ZIP",
        "SF_SPONS_PHONE_NUM", "SF_BUSINESS_CODE", "SF_TOT_ACT_PARTCP_EOY_CNT",
        "SF_PLAN_YEAR_BEGIN_DATE", "SF_ADMIN_MANUAL_SIGNED_NAME",
    ]
    sf_zip = _make_zip(
        tmp_path / "sf.zip",
        "f_5500_sf_2025_latest.csv",
        sf_cols,
        [
            {
                "SF_SPONS_EIN": "333333333", "SF_PLAN_NUM": "001",
                "SF_SPONSOR_NAME": "WASATCH LABS LLC", "SF_PLAN_NAME": "401K",
                "SF_SPONS_US_CITY": "SALT LAKE CITY", "SF_SPONS_US_STATE": "UT",
                "SF_SPONS_US_ZIP": "84101", "SF_SPONS_PHONE_NUM": "8015550123",
                "SF_BUSINESS_CODE": "541714", "SF_TOT_ACT_PARTCP_EOY_CNT": "48",
                "SF_PLAN_YEAR_BEGIN_DATE": "2025-01-01", "SF_ADMIN_MANUAL_SIGNED_NAME": "MARK LEE",
            },
        ],
    )
    store = SqliteStorage(tmp_path / "main.db")
    n = ingest_universe_b(
        sf_zip, form_year=2025, storage=store, source_date=date(2026, 11, 2),
        target_naics_prefixes=("541",),
    )
    assert n == 1
    emp = store.get_employer("333333333")
    assert emp is not None and emp.universe == Universe.B_UNDER_100 and emp.geo == "SLC"
    plans = store.get_plans_for_employer("333333333")
    assert plans[0].renewal_date is None
    assert plans[0].renewal_date_status == RenewalDateStatus.UNKNOWN
    store.close()


def test_401k_partners_excludes_national_recordkeepers_and_flags_ca_attorneys(tmp_path: Path) -> None:
    f5500_zip = _make_zip(
        tmp_path / "f5500_p.zip",
        "f_5500_2025_latest.csv",
        ["ACK_ID", "SPONS_DFE_EIN", "TYPE_PENSION_BNFT_CODE", "SPONS_DFE_MAIL_US_STATE", "SPONS_DFE_MAIL_US_ZIP"],
        [
            {"ACK_ID": "P1", "SPONS_DFE_EIN": "100000001", "TYPE_PENSION_BNFT_CODE": "2J", "SPONS_DFE_MAIL_US_STATE": "CA", "SPONS_DFE_MAIL_US_ZIP": "92121"},
            {"ACK_ID": "P2", "SPONS_DFE_EIN": "100000002", "TYPE_PENSION_BNFT_CODE": "2J", "SPONS_DFE_MAIL_US_STATE": "CA", "SPONS_DFE_MAIL_US_ZIP": "92122"},
        ],
    )
    schc_zip = _make_zip(
        tmp_path / "schc.zip",
        "f_sch_c_part1_item2_2025_latest.csv",
        ["ACK_ID", "PROVIDER_OTHER_NAME", "PROVIDER_OTHER_EIN", "PROVIDER_OTHER_US_STATE"],
        [
            {"ACK_ID": "P1", "PROVIDER_OTHER_NAME": "FIDELITY INVESTMENTS", "PROVIDER_OTHER_EIN": "042033129", "PROVIDER_OTHER_US_STATE": "MA"},
            {"ACK_ID": "P2", "PROVIDER_OTHER_NAME": "FIDELITY INVESTMENTS", "PROVIDER_OTHER_EIN": "042033129", "PROVIDER_OTHER_US_STATE": "MA"},
            {"ACK_ID": "P1", "PROVIDER_OTHER_NAME": "COASTAL ERISA LAW LLP", "PROVIDER_OTHER_EIN": "951234567", "PROVIDER_OTHER_US_STATE": "CA"},
            {"ACK_ID": "P2", "PROVIDER_OTHER_NAME": "COASTAL ERISA LAW LLP", "PROVIDER_OTHER_EIN": "951234567", "PROVIDER_OTHER_US_STATE": "CA"},
        ],
    )
    store = SqliteStorage(tmp_path / "main.db")
    n = ingest_401k_partners(
        f5500_zip, schc_zip, form_year=2025, storage=store, source_date=date(2026, 11, 2), min_employers=2
    )
    assert n == 1
    partners = store.list_partners(min_employers=2)
    assert len(partners) == 1
    assert partners[0].name == "COASTAL ERISA LAW LLP"
    assert partners[0].is_ca_attorney is True  # Cal. Ins. Code §1724
    store.close()
