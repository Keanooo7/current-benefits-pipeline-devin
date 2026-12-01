"""End-to-end integration test: ingest -> score -> draft -> verify -> digest/CSV -> opt-out."""

from __future__ import annotations

import csv
import io
import zipfile
from datetime import date
from pathlib import Path

from cb_pipeline.cli import PipelineConfig, export_carrier_handcheck, run_ingest, run_weekly
from cb_pipeline.drafting import FooterConfig
from cb_pipeline.storage import SqliteStorage


def _wzip(path: Path, csv_name: str, rows: list[dict[str, str]]) -> Path:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(csv_name, buf.getvalue())
    return path


def test_full_e2e_pipeline_and_opt_out(tmp_path: Path) -> None:
    f5500_24 = _wzip(
        tmp_path / "f5500_24.zip",
        "f5500_24.csv",
        [{
            "ACK_ID": "ACK24", "SPONS_DFE_EIN": "111222333", "SPONS_DFE_PN": "501",
            "SPONSOR_DFE_NAME": "PACIFIC MEDTECH INC", "SPONS_DFE_MAIL_US_STATE": "CA",
            "SPONS_DFE_MAIL_US_ZIP": "92121", "SPONS_DFE_MAIL_US_CITY": "SAN DIEGO",
            "BUSINESS_CODE": "541714", "SPONS_DFE_PHONE_NUM": "8585550199",
            "TYPE_WELFARE_BNFT_CODE": "4A", "TYPE_PLAN_ENTITY_CD": "2",
            "COLLECTIVE_BARGAIN_IND": "0", "TOT_ACTIVE_PARTCP_CNT": "140",
            "FORM_PLAN_YEAR_BEGIN_DATE": "2024-05-01", "SPONS_SIGNED_NAME": "OLD SIGNER",
            "ADMIN_MANUAL_SIGNED_NAME": "", "SPONS_MANUAL_SIGNED_NAME": "", "ADMIN_SIGNED_NAME": "",
        }],
    )
    scha_24 = _wzip(
        tmp_path / "scha_24.zip",
        "scha_24.csv",
        [{
            "ACK_ID": "ACK24", "WLFR_BNFT_HEALTH_IND": "1",
            "INS_CARRIER_NAME": "BLUE SHIELD OF CA", "INS_CARRIER_EIN": "941111111",
            "INS_CARRIER_NAIC_CODE": "11111", "INS_POLICY_TO_DATE": "2025-04-30",
            "INS_BROKER_COMM_TOT_AMT": "25000", "INS_BROKER_FEES_TOT_AMT": "0",
        }],
    )
    f5500_25 = _wzip(
        tmp_path / "f5500_25.zip",
        "f5500_25.csv",
        [{
            "ACK_ID": "ACK25", "SPONS_DFE_EIN": "111222333", "SPONS_DFE_PN": "501",
            "SPONSOR_DFE_NAME": "PACIFIC MEDTECH INC", "SPONS_DFE_MAIL_US_STATE": "CA",
            "SPONS_DFE_MAIL_US_ZIP": "92121", "SPONS_DFE_MAIL_US_CITY": "SAN DIEGO",
            "BUSINESS_CODE": "541714", "SPONS_DFE_PHONE_NUM": "8585550199",
            "TYPE_WELFARE_BNFT_CODE": "4A", "TYPE_PLAN_ENTITY_CD": "2",
            "COLLECTIVE_BARGAIN_IND": "0", "TOT_ACTIVE_PARTCP_CNT": "210",
            "FORM_PLAN_YEAR_BEGIN_DATE": "2025-05-01", "SPONS_SIGNED_NAME": "",
            "ADMIN_MANUAL_SIGNED_NAME": "NEW SIGNER", "SPONS_MANUAL_SIGNED_NAME": "", "ADMIN_SIGNED_NAME": "",
        }],
    )
    scha_25 = _wzip(
        tmp_path / "scha_25.zip",
        "scha_25.csv",
        [{
            "ACK_ID": "ACK25", "WLFR_BNFT_HEALTH_IND": "1",
            "INS_CARRIER_NAME": "HEALTH NET OF CALIFORNIA", "INS_CARRIER_EIN": "952222222",
            "INS_CARRIER_NAIC_CODE": "22222", "INS_POLICY_TO_DATE": "2026-04-30",
            "INS_BROKER_COMM_TOT_AMT": "42000", "INS_BROKER_FEES_TOT_AMT": "2000",
        }],
    )
    sf_25 = _wzip(
        tmp_path / "sf_25.zip",
        "sf_25.csv",
        [{
            "ACK_ID": "SF1", "SF_SPONS_EIN": "444555666", "SF_PLAN_NUM": "001",
            "SF_SPONSOR_NAME": "OC DESIGN STUDIO", "SF_SPONS_US_STATE": "CA",
            "SF_SPONS_US_ZIP": "92618", "SF_SPONS_US_CITY": "IRVINE",
            "SF_BUSINESS_CODE": "541430", "SF_SPONS_PHONE_NUM": "9495550100",
            "SF_TOT_PARTCP_BOY_CNT": "45", "SF_TOT_ACT_PARTCP_CNT": "45",
            "SF_PLAN_YEAR_BEGIN_DATE": "2025-01-01", "SF_SPONS_SIGNED_NAME": "ALEX KIM",
            "SF_SPONS_MANUAL_SIGNED_NAME": "", "SF_ADMIN_SIGNED_NAME": "", "SF_ADMIN_MANUAL_SIGNED_NAME": "",
        }],
    )

    cfg = PipelineConfig(
        main_db=tmp_path / "pipeline.db",
        steve_only_db=tmp_path / "steve_only.db",
        output_dir=tmp_path / "out",
        footer_cfg=FooterConfig(ca_license="CA Lic. #0A12345"),
    )
    as_of = date(2026, 11, 30)
    counts = run_ingest(
        cfg,
        f5500_2024=f5500_24, scha_2024=scha_24,
        f5500_2025=f5500_25, scha_2025=scha_25,
        sf_2025=sf_25, as_of=as_of, source_date=date(2026, 11, 2),
    )
    assert counts["universe_a_2025"] == 1
    assert counts["universe_b_2025"] == 1

    summary = run_weekly(cfg, as_of=as_of)
    assert summary.digest_path.exists()
    assert summary.csv_path.exists()
    assert summary.calibration_path.exists()
    assert summary.funnel.tier_a_count == 1

    md = summary.digest_path.read_text(encoding="utf-8")
    assert "PACIFIC MEDTECH INC" in md
    assert "[STEVE ONLY — NEVER IN OUTREACH]" in md
    assert "$42,000" in md

    hc = export_carrier_handcheck(cfg, tmp_path / "out" / "hc.csv")
    assert len(hc.read_text(encoding="utf-8").splitlines()) == 2  # header + 1 switch

    # Account-wide opt-out suppresses future digests
    store = SqliteStorage(cfg.main_db)
    store.mark_account_opted_out("111222333")
    store.close()
    summary2 = run_weekly(cfg, as_of=as_of)
    assert "PACIFIC MEDTECH INC" not in summary2.digest_path.read_text(encoding="utf-8")
