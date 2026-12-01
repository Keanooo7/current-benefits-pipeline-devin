"""Unit tests for Slice 6: Ledger-only drafting & Monday digest/CSV delivery."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

from cb_pipeline.delivery import (
    export_digest_csv,
    render_monday_digest,
    select_hot_cards,
    select_weekly_batch,
)
from cb_pipeline.domain.models import (
    AccountBrief,
    ClaimType,
    Contact,
    Employer,
    LedgerRow,
    Plan,
    QualificationResult,
    ReferralPartner,
    RenewalDateStatus,
    ReviewLane,
    ScoreLevel,
    Signal,
    SourceType,
    SteveOnlyRecord,
    Tier,
    Universe,
    WeeklyFunnel,
)
from cb_pipeline.drafting import FooterConfig, draft_outreach_sequence, sanitize_contact_for_ai
from cb_pipeline.verification import verify_draft


def test_ai_restricted_contact_is_stripped_before_llm() -> None:
    c = Contact(
        contact_id="c1", ein="111", name="Sarah Chen", persona="hr", title="VP HR",
        source="apollo", verified_date=date(2026, 11, 30), email="s@x.com",
        email_verified=True, ai_restricted=True,
    )
    sanitized = sanitize_contact_for_ai(c)
    assert sanitized["name"] == "[Recipient]"
    assert sanitized["title"] == ""


def test_draft_sequence_passes_verifier_as_green_and_respects_linkedin_cap() -> None:
    as_of = date(2026, 11, 30)
    emp = Employer("111", "PACIFIC BIOTECH", Universe.A_HEALTH_FILER, "SoCal", "SAN DIEGO", "CA", "92121", "541714", "8585550199", date(2026, 11, 2))
    plan = Plan("111", "501", 2025, 2025, "HEALTH", 184, date(2025, 5, 1), date(2027, 5, 1), RenewalDateStatus.KNOWN, "JANE", "JANE", date(2026, 11, 2))
    contact = Contact("c1", "111", "Sarah Chen", "hr", "VP People", "site", as_of, "sarah@pacific.com", True, "8585550101")
    lr = LedgerRow("lr5500", "111", SourceType.FORM_5500, "https://dol.gov", datetime(2026, 11, 2, 0, 0), 730, "PY2025 Form 5500 reports 184 active participants.", ClaimType.NUMBER, form_year=2025)

    drafts = draft_outreach_sequence(emp, plan, contact, [lr], [], footer_cfg=FooterConfig(ca_license="CA Lic. #0A12345"), linkedin_premium=False)
    assert len(drafts) == 3
    li = drafts[0]
    assert len(" ".join(s.text for s in li.sentences)) <= 200

    email = drafts[1]
    res = verify_draft(email, {"lr5500": lr}, contact, as_of=as_of)
    assert res.passed and res.lane == ReviewLane.GREEN


def test_weekly_cap_hot_cards_digest_and_csv(tmp_path: Path) -> None:
    as_of = date(2026, 11, 30)
    briefs: list[AccountBrief] = []
    for i in range(10):
        emp = Employer(f"10000000{i}", f"COMP {i}", Universe.A_HEALTH_FILER, "SoCal", "IRVINE", "CA", "92618", "541714", "9495550100", as_of)
        q = QualificationResult(emp.ein, Tier.A, ScoreLevel.HIGH, "fit", ScoreLevel.HIGH, "win", ScoreLevel.HIGH, "both", 10 - i, ("health_net_exit",))
        briefs.append(AccountBrief(emp, None, q, (), (Signal(f"s{i}", emp.ein, "health_net_exit", "HN", as_of, "lr1"),), (), ()))

    partners = [
        ReferralPartner("p1", "COASTAL LAW LLP", "991", "attorney", "CA", 8, ("100000000",), "sch_c", as_of, is_ca_attorney=True),
        ReferralPartner("p2", "LOCAL CPA LLP", "992", "cpa", "CA", 6, ("100000001",), "sch_c", as_of, is_ca_attorney=False),
    ]
    batch, top_p = select_weekly_batch(briefs, partners, max_universe_a=5, max_partners=2)
    assert len(batch) == 5
    assert len(top_p) == 2
    assert len(select_hot_cards(briefs, max_per_week=2)) == 2

    funnel = WeeklyFunnel(as_of, 3758, 32000, 10, 10, 0, 5, 3, 2, 0, 2)
    so = {"100000000": [SteveOnlyRecord("100000000", "501", 2025, 45000, 2000, 250.0, "Exec LTD check")]}
    md = render_monday_digest(batch, top_p, funnel, week_start=as_of, steve_only_by_ein=so)
    assert "CA §1724: NO REFERRAL FEES OR GIFTS" in md
    assert "[STEVE ONLY — NEVER IN OUTREACH]" in md

    csv_path = export_digest_csv(batch, tmp_path / "digest.csv")
    assert csv_path.exists()
    rows = csv_path.read_text(encoding="utf-8").splitlines()
    assert len(rows) == 6  # header + 5 rows
