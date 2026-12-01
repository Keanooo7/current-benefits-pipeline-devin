"""Adversarial unit tests for Slice 5: Ledger verifier & Green/Amber/Red lanes (SPEC-01 §9–§11)."""

from __future__ import annotations

from datetime import date, datetime

from cb_pipeline.domain.models import (
    ClaimType,
    Contact,
    DraftMessage,
    DraftSentence,
    LedgerRow,
    ReviewLane,
    SourceType,
)
from cb_pipeline.verification import round_participant_count, verify_draft, verify_sentence_code


class _FakeLLM:
    def __init__(self, flag_wider: bool = False) -> None:
        self.flag_wider = flag_wider

    def check_wider_than_quote(self, sentence: str, quotes: list[str]) -> tuple[bool, str]:
        return (self.flag_wider, "claims more than quote" if self.flag_wider else "supported")

    def generate_draft_text(self, prompt: str) -> str:
        return ""


def _ledger() -> dict[str, LedgerRow]:
    return {
        "lr5500": LedgerRow(
            id="lr5500",
            ein="111",
            source_type=SourceType.FORM_5500,
            url="https://dol.gov/f5500",
            fetched_at=datetime(2026, 11, 2, 0, 0),
            max_age_days=730,
            exact_quote="PY2025 Form 5500 reports 184 active participants.",
            claim_type=ClaimType.NUMBER,
            form_year=2025,
        ),
        "lrnews_stale": LedgerRow(
            id="lrnews_stale",
            ein="111",
            source_type=SourceType.NEWS,
            url="https://news.test/old",
            fetched_at=datetime(2026, 7, 1, 0, 0),
            max_age_days=90,
            exact_quote="Company opened a new San Diego office.",
            claim_type=ClaimType.NEWS,
        ),
        "lr_rule_secondary": LedgerRow(
            id="lr_rule_secondary",
            ein="111",
            source_type=SourceType.NEWS,
            url="https://lawfirm.blog/summary",
            fetched_at=datetime(2026, 11, 20, 0, 0),
            max_age_days=90,
            exact_quote="Employers must file by July 31.",
            claim_type=ClaimType.DEADLINE,
            is_primary_source=False,
        ),
        "lr_rule_primary": LedgerRow(
            id="lr_rule_primary",
            ein="111",
            source_type=SourceType.STATUTE_PRIMARY,
            url="https://dol.gov/ebsa/notice",
            fetched_at=datetime(2026, 11, 20, 0, 0),
            max_age_days=365,
            exact_quote="Form 5500 is due by July 31.",
            claim_type=ClaimType.DEADLINE,
            is_primary_source=True,
        ),
    }


def _contact(verified: bool = True) -> Contact:
    return Contact(
        contact_id="c1",
        ein="111",
        name="Sarah Chen",
        persona="hr",
        title="VP People",
        source="site",
        verified_date=date(2026, 11, 30),
        email="sarah@acme.com",
        email_verified=verified,
    )


VALID_FOOTER = (
    "Steve Mezei | Founder, Current Benefits Insurance Services\n"
    "CA Lic. #0A12345\n"
    "123 Main St, Irvine, CA 92618 | 888-860-3569\n"
    "Reply STOP to opt out of future emails."
)


def test_rounding_rule() -> None:
    assert round_participant_count(184) == 180
    assert round_participant_count(213) == 225


def test_adversarial_sentence_cuts() -> None:
    ledger = _ledger()
    as_of = date(2026, 11, 30)

    # Missing row ID
    ok, reason, _ = verify_sentence_code(DraftSentence("No citation here.", ()), ledger, as_of)
    assert not ok and reason == "missing_ledger_row_id"

    # Stale news (>90d)
    ok, reason, _ = verify_sentence_code(DraftSentence("Opened a new San Diego office.", ("lrnews_stale",)), ledger, as_of)
    assert not ok and reason.startswith("stale_source:")

    # Calling 5500 participants "employees"
    ok, reason, _ = verify_sentence_code(
        DraftSentence("Your 2025 filing shows about 180 employees.", ("lr5500",)), ledger, as_of
    )
    assert not ok and reason == "5500_participants_called_employees"

    # Missing filing year beside 5500 figure
    ok, reason, _ = verify_sentence_code(
        DraftSentence("Your filing shows about 180 participants.", ("lr5500",)), ledger, as_of
    )
    assert not ok and reason == "missing_5500_filing_year"

    # Unquoted number
    ok, reason, _ = verify_sentence_code(
        DraftSentence("Your 2025 filing shows 250 participants.", ("lr5500",)), ledger, as_of
    )
    assert not ok and reason == "unquoted_number:250"

    # Banned topic (broker pay / WARN / Edelman)
    ok, reason, _ = verify_sentence_code(
        DraftSentence("Your 2025 broker commission was high for 184 participants.", ("lr5500",)), ledger, as_of
    )
    assert not ok and reason == "banned_topic:broker_pay"

    # Secondary source for deadline cut
    ok, reason, _ = verify_sentence_code(
        DraftSentence("Employers must file by July 31.", ("lr_rule_secondary",), contains_deadline_or_rule=True),
        ledger,
        as_of,
    )
    assert not ok and reason == "deadline_or_rule_requires_primary_source"

    # Valid rounded 5500 sentence passes!
    ok, reason, red = verify_sentence_code(
        DraftSentence("Your 2025 filing shows about 180 active participants.", ("lr5500",)), ledger, as_of
    )
    assert ok and reason == "" and red is False


def test_green_amber_red_lane_routing_and_email_footer() -> None:
    ledger = _ledger()
    as_of = date(2026, 11, 30)
    good_sent = DraftSentence("Your 2025 filing shows about 180 active participants.", ("lr5500",))

    # 1. Clean + verified contact -> GREEN
    draft_ok = DraftMessage("111", "c1", "email", "2025 benefits snapshot", (good_sent,), footer=VALID_FOOTER)
    res_g = verify_draft(draft_ok, ledger, _contact(verified=True), as_of=as_of, llm=_FakeLLM(False))
    assert res_g.passed and res_g.lane == ReviewLane.GREEN

    # 2. Unverified contact -> AMBER
    res_a1 = verify_draft(draft_ok, ledger, _contact(verified=False), as_of=as_of, llm=_FakeLLM(False))
    assert res_a1.passed and res_a1.lane == ReviewLane.AMBER

    # 3. LLM flags wider than quote -> AMBER
    res_a2 = verify_draft(draft_ok, ledger, _contact(verified=True), as_of=as_of, llm=_FakeLLM(True))
    assert res_a2.passed and res_a2.lane == ReviewLane.AMBER

    # 4. Primary-source deadline -> RED (Steve sign-off per Cal. Ins. Code §790.03(b))
    rule_sent = DraftSentence("Form 5500 is due by July 31.", ("lr_rule_primary",), contains_deadline_or_rule=True)
    draft_red = DraftMessage("111", "c1", "email", "Filing timing", (rule_sent,), footer=VALID_FOOTER)
    res_r = verify_draft(draft_red, ledger, _contact(verified=True), as_of=as_of, llm=_FakeLLM(False))
    assert res_r.passed and res_r.lane == ReviewLane.RED

    # 5. Missing CA license footer -> RED + failed
    draft_bad_footer = DraftMessage("111", "c1", "email", "Re: quick note", (good_sent,), footer="Thanks, Steve")
    res_bad = verify_draft(draft_bad_footer, ledger, _contact(verified=True), as_of=as_of)
    assert not res_bad.passed and res_bad.lane == ReviewLane.RED
    assert any("deceptive_subject_line" in w for w in res_bad.warnings)
    assert any("missing_ca_license_number" in w for w in res_bad.warnings)
