"""Pure-Python qualification, trigger detection, scoring & calibration (SPEC-01 §6–§7).

ZERO I/O: depends only on cb_pipeline.domain.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date

from cb_pipeline.domain.models import (
    Contact,
    Employer,
    Plan,
    QualificationResult,
    RenewalDateStatus,
    ScoreLevel,
    Signal,
    Tier,
    Universe,
)


@dataclass(frozen=True)
class ScoringConfig:
    headcount_pct_threshold: float = 0.30
    headcount_abs_threshold: int = 30
    enable_medical_carrier_change_trigger: bool = False  # Gated on 20-plan hand check (SPEC-01 §6)
    window_min_days: int = 90
    window_max_days: int = 180
    cooldown_days: int = 56  # 8 weeks
    apply_warn_penalty: bool = True
    target_naics_prefixes: tuple[str, ...] = ()
    max_trigger_rate_cap: float = 0.10


def _pick_latest_pair(plans: list[Plan]) -> tuple[Plan | None, Plan | None]:
    if not plans:
        return None, None
    health = [p for p in plans if p.is_health]
    pool = health if health else plans
    ordered = sorted(pool, key=lambda p: (p.form_year, p.participants or 0), reverse=True)
    latest = ordered[0]
    prior = next(
        (p for p in ordered[1:] if p.plan_number == latest.plan_number and p.form_year < latest.form_year),
        None,
    )
    return latest, prior


def detect_yoy_signals(
    plans: list[Plan],
    config: ScoringConfig = ScoringConfig(),
) -> tuple[list[str], str | None]:
    """Return (confirmed_yoy_triggers, signer_refresh_note)."""
    latest, prior = _pick_latest_pair(plans)
    if latest is None or prior is None:
        return [], None

    triggers: list[str] = []
    # Headcount swing: provisional 30% and >=30 heads (SPEC-01 §6 D11)
    if latest.participants is not None and prior.participants and prior.participants > 0:
        diff = latest.participants - prior.participants
        if abs(diff) >= config.headcount_abs_threshold and abs(diff) / prior.participants >= config.headcount_pct_threshold:
            direction = "up" if diff > 0 else "down"
            triggers.append(f"headcount_swing_{direction}")
        # Crossing 50 or 100 participants
        for boundary in (50, 100):
            if prior.participants < boundary <= latest.participants:
                triggers.append(f"crossed_{boundary}_participants")

    # Stop-loss newly appearing (fully insured -> self-funded)
    if latest.has_stop_loss and not prior.has_stop_loss:
        triggers.append("stop_loss_adopted")

    # Medical carrier change by normalized carrier_id (gated by config until hand-checked)
    if config.enable_medical_carrier_change_trigger:
        curr_med = {c.carrier_id for c in latest.carriers if c.is_health and c.carrier_id}
        prev_med = {c.carrier_id for c in prior.carriers if c.is_health and c.carrier_id}
        if curr_med and prev_med and curr_med != prev_med:
            triggers.append("medical_carrier_change")

    # Signer change is NOT a trigger (SPEC-01 §6 D08) — contact refresh note only
    signer_note: str | None = None
    if latest.signer_norm and prior.signer_norm and latest.signer_norm != prior.signer_norm:
        signer_note = f"Signer changed from {prior.signer_name} to {latest.signer_name} (contact-refresh note)"

    return triggers, signer_note


def qualify_employer(
    employer: Employer,
    plans: list[Plan],
    contacts: list[Contact],
    signals: list[Signal],
    *,
    as_of: date,
    last_touch: date | None = None,
    has_referral_path: bool = False,
    config: ScoringConfig = ScoringConfig(),
) -> QualificationResult:
    """Compute Fit/Timing/Reach scores, starting-prior points, cooldown, and Tier A/B/C."""
    latest, _ = _pick_latest_pair(plans)

    # 1. Fit score
    if config.target_naics_prefixes:
        if any(employer.naics.startswith(p) for p in config.target_naics_prefixes):
            fit, fit_reason = ScoreLevel.HIGH, f"Target industry NAICS {employer.naics} in {employer.geo}"
        else:
            fit, fit_reason = ScoreLevel.LOW, f"Outside target NAICS ({employer.naics})"
    else:
        if employer.universe == Universe.A_HEALTH_FILER and latest and latest.participants and 100 <= latest.participants <= 500:
            fit, fit_reason = ScoreLevel.HIGH, f"Core 100-500 participant group ({latest.participants}) in {employer.geo}"
        elif employer.universe == Universe.A_HEALTH_FILER:
            fit, fit_reason = ScoreLevel.MEDIUM, f"Universe A health filer in {employer.geo}"
        else:
            fit, fit_reason = ScoreLevel.MEDIUM, f"Universe B under-100 employer in {employer.geo}"

    # 2. Signals & Triggers
    yoy_triggers, signer_note = detect_yoy_signals(plans, config=config)
    warn_present = any(s.signal_type == "warn_internal" for s in signals)
    outreach_signals = [s for s in signals if s.outreach_allowed and s.confirmed]
    all_triggers: list[str] = list(dict.fromkeys([s.signal_type for s in outreach_signals] + yoy_triggers))

    # 3. Cooldown check (8 weeks unless a newer signal arrived after last_touch)
    in_cooldown = False
    if last_touch is not None and (as_of - last_touch).days < config.cooldown_days:
        has_newer_signal = any(s.observed_at > last_touch for s in outreach_signals)
        if not has_newer_signal:
            in_cooldown = True

    # 4. Timing score
    inside_window = False
    off_cycle = False
    if employer.universe == Universe.B_UNDER_100:
        if all_triggers:
            timing, timing_reason = ScoreLevel.HIGH, f"Universe B triggered ({', '.join(all_triggers[:2])})"
        else:
            timing, timing_reason = ScoreLevel.UNKNOWN, "Universe B has no renewal date; awaiting trigger"
    elif latest and latest.renewal_date is not None:
        days_to_renewal = (latest.renewal_date - as_of).days
        off_cycle = not (latest.renewal_date.month == 1 and latest.renewal_date.day == 1)
        status_tag = latest.renewal_date_status.value
        if config.window_min_days <= days_to_renewal <= config.window_max_days:
            inside_window = True
            timing = ScoreLevel.HIGH if latest.renewal_date_status == RenewalDateStatus.KNOWN else ScoreLevel.MEDIUM
            timing_reason = f"Renewal {latest.renewal_date.isoformat()} ({status_tag}), {days_to_renewal}d out"
        elif 0 <= days_to_renewal < config.window_min_days:
            timing, timing_reason = ScoreLevel.LOW, f"Late window ({days_to_renewal}d to {latest.renewal_date.isoformat()})"
        else:
            timing, timing_reason = ScoreLevel.LOW, f"Outside window ({days_to_renewal}d to {latest.renewal_date.isoformat()})"
    else:
        timing, timing_reason = ScoreLevel.UNKNOWN, "Renewal date unknown"

    # 5. Reach score (two personas: finance + HR; lead with HR where open)
    active_contacts = [c for c in contacts if not c.opted_out]
    has_hr = any(c.persona == "hr" and (c.email_verified or c.phone) for c in active_contacts)
    has_fin = any(c.persona == "finance" and (c.email_verified or c.phone) for c in active_contacts)
    has_lead = any(c.phone or c.email for c in active_contacts) or bool(employer.phone)
    if has_hr and has_fin:
        reach, reach_reason = ScoreLevel.HIGH, "Both HR and finance contacts reachable"
    elif has_hr:
        reach, reach_reason = ScoreLevel.MEDIUM, "HR contact reachable (preferred first persona)"
    elif has_fin:
        reach, reach_reason = ScoreLevel.MEDIUM, "Finance contact reachable"
    elif has_lead:
        reach, reach_reason = ScoreLevel.LOW, "Signer name/business phone lead only; needs email enrichment"
    else:
        reach, reach_reason = ScoreLevel.UNKNOWN, "No contact route found"

    # 6. Starting prior points (SPEC-01 §6: fixed priors, never self-rewritten)
    points = 0
    points += 3 * min(len(all_triggers), 2)
    if inside_window:
        points += 3
    if off_cycle:
        points += 1
    if has_referral_path:
        points += 3
    if has_hr and has_fin:
        points += 2
    warn_penalty = False
    if warn_present and config.apply_warn_penalty:
        points -= 2
        warn_penalty = True

    # 7. Tier derivation
    if in_cooldown or employer.do_not_contact or employer.is_client:
        tier = Tier.C
    elif employer.universe == Universe.B_UNDER_100:
        tier = Tier.A if (all_triggers and fit != ScoreLevel.LOW) else Tier.C
    else:
        if all_triggers and (inside_window or "health_net_exit" in all_triggers):
            tier = Tier.A
        elif inside_window and fit != ScoreLevel.LOW:
            tier = Tier.B
        else:
            tier = Tier.C

    return QualificationResult(
        ein=employer.ein,
        tier=tier,
        fit=fit,
        fit_reason=fit_reason,
        timing=timing,
        timing_reason=timing_reason,
        reach=reach,
        reach_reason=reach_reason,
        priority_points=points,
        triggers=tuple(all_triggers),
        signer_refresh_note=signer_note,
        in_cooldown=in_cooldown,
        warn_penalty_applied=warn_penalty,
    )


def calibrate_trigger_rates(
    results: list[QualificationResult],
    *,
    cap: float = 0.10,
) -> tuple[dict[str, float], list[str]]:
    """Return (trigger_rate_by_name, triggers_exceeding_cap) per SPEC-01 §6 calibration rule."""
    n = len(results)
    if n == 0:
        return {}, []
    counts: Counter[str] = Counter()
    for res in results:
        for trig in set(res.triggers):
            counts[trig] += 1
    rates = {k: round(v / n, 4) for k, v in sorted(counts.items())}
    over_cap = [k for k, rate in rates.items() if rate > cap]
    return rates, over_cap
