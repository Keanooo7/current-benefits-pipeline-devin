"""Composition root for Current Benefits pipeline (SPEC-01 v0.4).

This is the ONLY layer allowed to import concrete adapters alongside business logic.
"""

from __future__ import annotations

import csv
import uuid
from dataclasses import dataclass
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
    Contact,
    DraftMessage,
    Plan,
    ReviewLane,
    RunLogEntry,
    Signal,
    Tier,
    Universe,
    VerificationResult,
    WeeklyFunnel,
)
from cb_pipeline.drafting import FooterConfig, draft_outreach_sequence
from cb_pipeline.ingest import ingest_401k_partners, ingest_universe_a, ingest_universe_b
from cb_pipeline.scoring import ScoringConfig, calibrate_trigger_rates, qualify_employer
from cb_pipeline.storage import SqliteSteveOnlyStore, SqliteStorage
from cb_pipeline.verification import verify_draft


@dataclass(frozen=True)
class PipelineConfig:
    main_db: Path
    steve_only_db: Path
    output_dir: Path
    max_universe_a: int = 7
    max_universe_b: int = 3
    max_partners: int = 3
    footer_cfg: FooterConfig = FooterConfig()
    linkedin_premium: bool = False
    target_naics: tuple[str, ...] = ()
    allow_utah_outreach: bool = True


@dataclass(frozen=True)
class WeeklyRunSummary:
    run_id: str
    digest_path: Path
    csv_path: Path
    calibration_path: Path
    funnel: WeeklyFunnel
    alerts: tuple[str, ...]


def run_ingest(
    cfg: PipelineConfig,
    *,
    f5500_2024: Path | None = None,
    scha_2024: Path | None = None,
    f5500_2025: Path | None = None,
    scha_2025: Path | None = None,
    sf_2025: Path | None = None,
    schc_2025: Path | None = None,
    as_of: date | None = None,
    source_date: date | None = None,
) -> dict[str, int]:
    """Ingest DOL PY2024 base + PY2025 overlay + Universe B + 401(k) Schedule C partners."""
    today = as_of or date.today()
    src_dt = source_date or today
    run_id = f"ingest-{today.isoformat()}-{uuid.uuid4().hex[:8]}"
    started = datetime.utcnow()
    store = SqliteStorage(cfg.main_db)
    so_store = SqliteSteveOnlyStore(cfg.steve_only_db)
    counts: dict[str, int] = {}
    try:
        if f5500_2024 and scha_2024:
            counts["universe_a_2024"] = ingest_universe_a(
                f5500_2024,
                scha_2024,
                form_year=2024,
                storage=store,
                steve_only=so_store,
                as_of=today,
                source_date=src_dt,
            )
        if f5500_2025 and scha_2025:
            counts["universe_a_2025"] = ingest_universe_a(
                f5500_2025,
                scha_2025,
                form_year=2025,
                storage=store,
                steve_only=so_store,
                as_of=today,
                source_date=src_dt,
            )
        if sf_2025:
            counts["universe_b_2025"] = ingest_universe_b(
                sf_2025,
                form_year=2025,
                storage=store,
                source_date=src_dt,
                target_naics_prefixes=cfg.target_naics or None,
            )
        if f5500_2025 and schc_2025:
            counts["partners_401k_2025"] = ingest_401k_partners(
                f5500_2025,
                schc_2025,
                form_year=2025,
                storage=store,
                source_date=src_dt,
            )
        store.append_run_log(
            RunLogEntry(
                run_id=run_id,
                stage="dol_ingest",
                started_at=started,
                finished_at=datetime.utcnow(),
                status="ok",
                rows_processed=sum(counts.values()),
                message=str(counts),
            )
        )
        return counts
    except Exception as exc:
        store.append_run_log(
            RunLogEntry(
                run_id=run_id,
                stage="dol_ingest",
                started_at=started,
                finished_at=datetime.utcnow(),
                status="error",
                rows_processed=sum(counts.values()),
                message=str(exc),
            )
        )
        raise
    finally:
        store.close()
        so_store.close()


def run_weekly(
    cfg: PipelineConfig,
    *,
    as_of: date | None = None,
    scoring_cfg: ScoringConfig | None = None,
) -> WeeklyRunSummary:
    """Score, calibrate, draft, verify, and emit Monday digest + CSV + calibration report."""
    today = as_of or date.today()
    s_cfg = scoring_cfg or ScoringConfig()
    run_id = f"weekly-{today.isoformat()}-{uuid.uuid4().hex[:8]}"
    started = datetime.utcnow()
    cfg.output_dir.mkdir(parents=True, exist_ok=True)

    store = SqliteStorage(cfg.main_db)
    so_store = SqliteSteveOnlyStore(cfg.steve_only_db)
    alerts: list[str] = []

    try:
        employers = store.list_employers(include_excluded=False)
        if not cfg.allow_utah_outreach:
            employers = [e for e in employers if e.state.upper() != "UT"]

        partners = store.list_partners()
        partner_eins = {ein for p in partners for ein in p.served_eins}

        ua_count = sum(1 for e in employers if e.universe == Universe.A_HEALTH_FILER)
        ub_count = sum(1 for e in employers if e.universe == Universe.B_UNDER_100)

        qual_results = []
        emp_context: dict[str, tuple[list[Plan], list[Contact], list[Signal]]] = {}
        for emp in employers:
            plans = store.get_plans_for_employer(emp.ein)
            contacts = store.get_contacts_for_employer(emp.ein)
            signals = store.get_signals_for_employer(emp.ein)
            last_touch = store.last_outreach_date(emp.ein)
            q = qualify_employer(
                emp,
                plans,
                contacts,
                signals,
                as_of=today,
                last_touch=last_touch,
                has_referral_path=(emp.ein in partner_eins),
                config=s_cfg,
            )
            qual_results.append((emp, q))
            emp_context[emp.ein] = (plans, contacts, signals)

        # Calibration check (SPEC-01 §6: <=10% trigger cap)
        rates, over_cap = calibrate_trigger_rates([q for _, q in qual_results], cap=0.10)
        for t in over_cap:
            alerts.append(f"TRIGGER_SPIKE: '{t}' fired on {rates[t]*100:.1f}% of accounts (>10% cap)")

        # Build briefs only for Tier A/B candidates (sorted by tier & points)
        tier_rank = {Tier.A: 0, Tier.B: 1, Tier.C: 2}
        candidates = [(e, q) for e, q in qual_results if q.tier in (Tier.A, Tier.B)]
        candidates.sort(key=lambda pair: (tier_rank[pair[1].tier], -pair[1].priority_points, pair[0].name))

        pool_limit_a = cfg.max_universe_a * 3
        pool_limit_b = cfg.max_universe_b * 3
        seen_a = 0
        seen_b = 0
        briefs: list[AccountBrief] = []
        dropped_drafts = 0
        total_drafts = 0

        for emp, q in candidates:
            if emp.universe == Universe.A_HEALTH_FILER:
                if seen_a >= pool_limit_a:
                    continue
                seen_a += 1
            else:
                if seen_b >= pool_limit_b:
                    continue
                seen_b += 1

            plans, contacts, signals = emp_context[emp.ein]
            latest_plan = plans[0] if plans else None
            ledger_rows = store.get_ledger_rows_for_employer(emp.ein)
            lr_by_id = {r.id: r for r in ledger_rows}

            primary_contact = (
                next((c for c in contacts if c.persona == "hr"), None)
                or (contacts[0] if contacts else Contact(
                    contact_id=f"fallback-{emp.ein}",
                    ein=emp.ein,
                    name=latest_plan.signer_name if latest_plan and latest_plan.signer_name else "Benefits Team",
                    persona="signer_lead",
                    title="Plan Signer",
                    source="dol_5500",
                    verified_date=today,
                    phone=emp.phone,
                ))
            )

            drafts = draft_outreach_sequence(
                emp,
                latest_plan,
                primary_contact,
                ledger_rows,
                signals,
                footer_cfg=cfg.footer_cfg,
                linkedin_premium=cfg.linkedin_premium,
            )
            verified_pairs: list[tuple[DraftMessage, VerificationResult]] = []
            for d in drafts:
                total_drafts += 1
                vr = verify_draft(d, lr_by_id, primary_contact, as_of=today)
                if not vr.kept_sentences:
                    dropped_drafts += 1
                verified_pairs.append((d, vr))

            stale_fields: list[str] = []
            if latest_plan and latest_plan.form_year <= today.year - 2:
                stale_fields.append(f"Form 5500 PY{latest_plan.form_year} (>12m old)")

            briefs.append(
                AccountBrief(
                    employer=emp,
                    plan=latest_plan,
                    qualification=q,
                    contacts=tuple(contacts),
                    signals=tuple(signals),
                    ledger_rows=tuple(ledger_rows),
                    drafts=tuple(verified_pairs),
                    stale_fields=tuple(stale_fields),
                )
            )

        cut_rate = (dropped_drafts / total_drafts) if total_drafts else 0.0
        if cut_rate > 0.20:
            alerts.append(
                f"VERIFIER_DROP_SPIKE: {dropped_drafts}/{total_drafts} drafts dropped all sentences (>20%)"
            )

        weekly_batch, top_partners = select_weekly_batch(
            briefs,
            partners,
            max_universe_a=cfg.max_universe_a,
            max_universe_b=cfg.max_universe_b,
            max_partners=cfg.max_partners,
        )
        _ = select_hot_cards(weekly_batch, max_per_week=2)

        green_n = amber_n = red_n = 0
        for b in weekly_batch:
            email_v = next((v for d, v in b.drafts if d.channel == "email"), None)
            if not email_v:
                continue
            if email_v.lane == ReviewLane.GREEN:
                green_n += 1
            elif email_v.lane == ReviewLane.AMBER:
                amber_n += 1
            else:
                red_n += 1

        funnel = WeeklyFunnel(
            week_start=today,
            universe_a_count=ua_count,
            universe_b_count=ub_count,
            scored_count=len(qual_results),
            tier_a_count=sum(1 for _, q in qual_results if q.tier == Tier.A),
            tier_b_count=sum(1 for _, q in qual_results if q.tier == Tier.B),
            briefed_count=len(weekly_batch),
            verified_green=green_n,
            verified_amber=amber_n,
            verified_red=red_n,
            partners_surfaced=len(top_partners),
        )

        # Fetch STEVE ONLY records strictly at final render time (never passed into drafting)
        so_by_ein = {b.employer.ein: so_store.get_steve_only(b.employer.ein) for b in weekly_batch}

        digest_md = render_monday_digest(
            weekly_batch,
            top_partners,
            funnel,
            week_start=today,
            steve_only_by_ein=so_by_ein,
        )
        digest_path = cfg.output_dir / f"monday_digest_{today.isoformat()}.md"
        digest_path.write_text(digest_md, encoding="utf-8")

        csv_path = export_digest_csv(weekly_batch, cfg.output_dir / f"monday_digest_{today.isoformat()}.csv")

        cal_lines = [
            f"# Trigger Calibration Report — {today.isoformat()}",
            "",
            f"- Total scored employers: **{len(qual_results)}** (Universe A: {ua_count}, Universe B: {ub_count})",
            f"- Tier A: **{funnel.tier_a_count}** | Tier B: **{funnel.tier_b_count}**",
            "",
            "## Trigger Firing Rates (10% Cap per SPEC-01 §6)",
            "",
            "| Trigger | Firing Rate | Status |",
            "|---|---:|---|",
        ]
        for trig, rate in sorted(rates.items(), key=lambda x: -x[1]):
            status = "OVER CAP (>10%)" if trig in over_cap else "OK (<=10%)"
            cal_lines.append(f"| `{trig}` | {rate*100:.2f}% | {status} |")
        if not rates:
            cal_lines.append("| *(none)* | 0.00% | OK |")
        if alerts:
            cal_lines.extend(["", "## Alerts", ""] + [f"- {a}" for a in alerts])

        cal_path = cfg.output_dir / f"calibration_{today.isoformat()}.md"
        cal_path.write_text("\n".join(cal_lines) + "\n", encoding="utf-8")

        store.append_run_log(
            RunLogEntry(
                run_id=run_id,
                stage="weekly_digest",
                started_at=started,
                finished_at=datetime.utcnow(),
                status="alert" if alerts else "ok",
                rows_processed=len(qual_results),
                verifier_cut_rate=cut_rate,
                message="; ".join(alerts),
            )
        )
        return WeeklyRunSummary(
            run_id=run_id,
            digest_path=digest_path,
            csv_path=csv_path,
            calibration_path=cal_path,
            funnel=funnel,
            alerts=tuple(alerts),
        )
    finally:
        store.close()
        so_store.close()


def export_carrier_handcheck(cfg: PipelineConfig, out_csv: Path, *, limit: int = 20) -> Path:
    """Export 20 medical-carrier-change plans for manual hand-check (SPEC-01 §17 #11)."""
    store = SqliteStorage(cfg.main_db)
    try:
        rows_out: list[dict[str, str]] = []
        for emp in store.list_employers(include_excluded=False):
            if emp.universe != Universe.A_HEALTH_FILER:
                continue
            plans = store.get_plans_for_employer(emp.ein)
            if len(plans) < 2:
                continue
            latest, prior = plans[0], plans[1]
            c_new = sorted({c.carrier_id for c in latest.carriers if c.is_health and c.carrier_id})
            c_old = sorted({c.carrier_id for c in prior.carriers if c.is_health and c.carrier_id})
            if c_new and c_old and c_new != c_old:
                rows_out.append(
                    {
                        "ein": emp.ein,
                        "employer_name": emp.name,
                        "state": emp.state,
                        "plan_number": latest.plan_number,
                        "prior_year": str(prior.form_year),
                        "prior_carriers": "; ".join(c_old),
                        "latest_year": str(latest.form_year),
                        "latest_carriers": "; ".join(c_new),
                        "manual_verdict_real_switch_or_noise": "",
                    }
                )
            if len(rows_out) >= limit:
                break
        out_csv.parent.mkdir(parents=True, exist_ok=True)
        fieldnames = [
            "ein", "employer_name", "state", "plan_number",
            "prior_year", "prior_carriers", "latest_year", "latest_carriers",
            "manual_verdict_real_switch_or_noise",
        ]
        with out_csv.open("w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=fieldnames)
            w.writeheader()
            w.writerows(rows_out)
        return out_csv
    finally:
        store.close()
