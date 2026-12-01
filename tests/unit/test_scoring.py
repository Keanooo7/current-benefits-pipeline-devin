"""Unit tests for Slice 3: Qualification, triggers, cooldown & calibration (SPEC-01 §6–§7)."""

from __future__ import annotations

from datetime import date

from cb_pipeline.domain.models import (
    Contact,
    Employer,
    Plan,
    RenewalDateStatus,
    ScoreLevel,
    Signal,
    Tier,
    Universe,
)
from cb_pipeline.scoring import (
    calibrate_trigger_rates,
    detect_yoy_signals,
    qualify_employer,
)


def _emp(universe: Universe = Universe.A_HEALTH_FILER, naics: str = "541714") -> Employer:
    return Employer(
        ein="123456789",
        name="COASTAL BIOTECH",
        universe=universe,
        geo="SoCal",
        city="SAN DIEGO",
        state="CA",
        zip_code="92121",
        naics=naics,
        phone="8585550100",
        source_date=date(2026, 11, 2),
    )


def _plan(year: int, part: int, signer: str, renewal: date | None = date(2027, 5, 1)) -> Plan:
    return Plan(
        ein="123456789",
        plan_number="501",
        form_year=year,
        plan_year=year,
        plan_name="HEALTH",
        participants=part,
        plan_year_begin_date=date(year, 5, 1),
        renewal_date=renewal,
        renewal_date_status=RenewalDateStatus.KNOWN if renewal else RenewalDateStatus.UNKNOWN,
        signer_name=signer,
        signer_norm=signer.upper(),
        source_date=date(2026, 11, 2),
    )


def test_signer_change_is_contact_note_never_a_trigger() -> None:
    p25 = _plan(2025, 150, "JANE SMITH")
    p24 = _plan(2024, 145, "JOHN DOE")
    triggers, note = detect_yoy_signals([p25, p24])
    assert triggers == []
    assert note is not None and "JOHN DOE" in note and "JANE SMITH" in note


def test_headcount_swing_requires_both_30pct_and_30_heads() -> None:
    # +20% (+30 heads) -> NOT triggered
    t1, _ = detect_yoy_signals([_plan(2025, 180, "A"), _plan(2024, 150, "A")])
    assert "headcount_swing_up" not in t1
    # +35% (+52 heads) -> triggered
    t2, _ = detect_yoy_signals([_plan(2025, 202, "A"), _plan(2024, 150, "A")])
    assert "headcount_swing_up" in t2


def test_tier_a_b_c_and_8_week_cooldown() -> None:
    as_of = date(2026, 11, 30)  # 2027-05-01 is 152 days out (inside 90-180d window)
    emp = _emp()
    p25 = _plan(2025, 200, "JANE")
    sig = Signal("s1", emp.ein, "health_net_exit", "Health Net listed", date(2026, 11, 15), "lr1")
    contacts = [
        Contact("c1", emp.ein, "HR Lead", "hr", "VP HR", "site", date(2026, 11, 15), "hr@x.com", True),
        Contact("c2", emp.ein, "CFO", "finance", "CFO", "site", date(2026, 11, 15), "cfo@x.com", True),
    ]

    # Inside window + trigger -> Tier A
    res_a = qualify_employer(emp, [p25], contacts, [sig], as_of=as_of)
    assert res_a.tier == Tier.A
    assert res_a.reach == ScoreLevel.HIGH
    assert res_a.priority_points == 3 + 3 + 1 + 2  # trigger + window + off-cycle + both contacts

    # Touched 20 days ago with no newer signal -> cooldown -> Tier C
    res_cool = qualify_employer(emp, [p25], contacts, [sig], as_of=as_of, last_touch=date(2026, 11, 20))
    assert res_cool.in_cooldown is True
    assert res_cool.tier == Tier.C

    # Inside window, no trigger -> Tier B
    res_b = qualify_employer(emp, [p25], contacts, [], as_of=as_of)
    assert res_b.tier == Tier.B


def test_warn_lowers_internal_score_never_enters_triggers() -> None:
    as_of = date(2026, 11, 30)
    warn = Signal("w1", "123456789", "warn_internal", "CA WARN filing", date(2026, 11, 10), "lrw", outreach_allowed=False)
    res = qualify_employer(_emp(), [_plan(2025, 180, "A")], [], [warn], as_of=as_of)
    assert res.warn_penalty_applied is True
    assert "warn_internal" not in res.triggers


def test_calibration_flags_trigger_above_10_percent_cap() -> None:
    as_of = date(2026, 11, 30)
    sig = Signal("s1", "123456789", "noisy_trigger", "x", as_of, "lr1")
    results = [qualify_employer(_emp(), [_plan(2025, 150, "A")], [], [sig], as_of=as_of) for _ in range(2)]
    results += [qualify_employer(_emp(), [_plan(2025, 150, "A")], [], [], as_of=as_of) for _ in range(8)]
    rates, over = calibrate_trigger_rates(results, cap=0.10)
    assert rates["noisy_trigger"] == 0.2
    assert over == ["noisy_trigger"]
