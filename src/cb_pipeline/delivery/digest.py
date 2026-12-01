"""Monday 7:00 PT digest renderer, CSV exporter, hot cards & weekly funnel scoreboard."""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

from cb_pipeline.domain.models import (
    AccountBrief,
    ReferralPartner,
    ReviewLane,
    SteveOnlyRecord,
    Tier,
    Universe,
    WeeklyFunnel,
)


def select_weekly_batch(
    briefs: list[AccountBrief],
    partners: list[ReferralPartner],
    *,
    max_universe_a: int = 7,
    max_universe_b: int = 3,
    max_partners: int = 3,
) -> tuple[list[AccountBrief], list[ReferralPartner]]:
    """Enforce explicit weekly volume cap so Steve stays under ~1 hr/week (SPEC-01 §9)."""
    tier_rank = {Tier.A: 0, Tier.B: 1, Tier.C: 2}
    eligible = [b for b in briefs if b.qualification.tier in (Tier.A, Tier.B)]
    eligible.sort(
        key=lambda b: (
            tier_rank[b.qualification.tier],
            -b.qualification.priority_points,
            b.employer.name,
        )
    )
    ua = [b for b in eligible if b.employer.universe == Universe.A_HEALTH_FILER][:max_universe_a]
    ub = [b for b in eligible if b.employer.universe == Universe.B_UNDER_100][:max_universe_b]
    top_partners = sorted(partners, key=lambda p: (-p.employer_count, p.name))[:max_partners]
    return ua + ub, top_partners


def select_hot_cards(briefs: list[AccountBrief], *, max_per_week: int = 2) -> list[AccountBrief]:
    """Mid-week Tier A hot cards, capped at 2 per week (SPEC-01 §11)."""
    tier_a = [b for b in briefs if b.qualification.tier == Tier.A and b.qualification.triggers]
    tier_a.sort(key=lambda b: (-b.qualification.priority_points, b.employer.name))
    return tier_a[:max_per_week]


def render_monday_digest(
    briefs: list[AccountBrief],
    partners: list[ReferralPartner],
    funnel: WeeklyFunnel,
    *,
    week_start: date,
    steve_only_by_ein: dict[str, list[SteveOnlyRecord]] | None = None,
) -> str:
    """Render copy-ready Monday 7:00 PT Markdown digest grouped by Review Lane."""
    lines: list[str] = [
        f"# Current Benefits Weekly Pipeline Digest — Week of {week_start.isoformat()}",
        "",
        "## Weekly Funnel Scoreboard",
        f"- Universe A (100–999 single-employer health): **{funnel.universe_a_count}**",
        f"- Universe B (under-100 retirement filers): **{funnel.universe_b_count}**",
        f"- Scored: **{funnel.scored_count}** | Tier A: **{funnel.tier_a_count}** | Tier B: **{funnel.tier_b_count}**",
        f"- Briefed this week: **{funnel.briefed_count}** "
        f"(Green: **{funnel.verified_green}**, Amber: **{funnel.verified_amber}**, Red: **{funnel.verified_red}**)",
        f"- Referral partners surfaced: **{funnel.partners_surfaced}**",
        "",
    ]

    for lane in (ReviewLane.GREEN, ReviewLane.AMBER, ReviewLane.RED):
        lane_items = [
            b for b in briefs
            if any(v.lane == lane for _, v in b.drafts)
            or (not b.drafts and lane == ReviewLane.AMBER)
        ]
        if not lane_items:
            continue
        action_hint = {
            ReviewLane.GREEN: "Skim and send (all code + wording checks passed, contact verified)",
            ReviewLane.AMBER: "Review wording or verify contact before sending",
            ReviewLane.RED: "Mandatory Steve sign-off (deadline/rule/new angle or compliance issue)",
        }[lane]
        lines.append(f"## {lane.value} Lane — {action_hint}")
        lines.append("")
        for b in lane_items:
            q = b.qualification
            emp = b.employer
            lines.append(f"### [{q.tier.value}] {emp.name} ({emp.city}, {emp.state} | EIN {emp.ein})")
            lines.append(
                f"- **Scores:** Fit={q.fit.value} ({q.fit_reason}) | "
                f"Timing={q.timing.value} ({q.timing_reason}) | "
                f"Reach={q.reach.value} ({q.reach_reason})"
            )
            if q.triggers:
                lines.append(f"- **Triggers:** {', '.join(q.triggers)}")
            if q.signer_refresh_note:
                lines.append(f"- **Contact note:** {q.signer_refresh_note}")
            if b.stale_fields:
                lines.append(f"- **Stale (>12m) fields:** {', '.join(b.stale_fields)}")
            if b.contacts:
                c_str = "; ".join(
                    f"{c.name} ({c.persona}{', ' + c.title if c.title else ''}, "
                    f"{c.email or 'no email'}, {c.phone or 'no phone'})"
                    for c in b.contacts[:2]
                )
                lines.append(f"- **Contacts:** {c_str}")
            for draft, ver in b.drafts:
                if ver.lane != lane:
                    continue
                body = " ".join(s.text for s in ver.kept_sentences)
                lines.append(f"- **{draft.channel.upper()}** [{ver.lane.value}]: {body}")
                if draft.subject:
                    lines.append(f"  - *Subject:* {draft.subject}")
                if ver.warnings:
                    lines.append(f"  - *Warnings:* {'; '.join(ver.warnings)}")
            # Footnotes (ledger provenance)
            if b.ledger_rows:
                fn = "; ".join(f"`{r.id}` ({r.source_type.value}, {r.fetched_at.date().isoformat()})" for r in b.ledger_rows[:4])
                lines.append(f"- **Sources:** {fn}")
            # STEVE ONLY block rendered strictly outside drafts
            so_list = (steve_only_by_ein or {}).get(emp.ein, [])
            if so_list:
                so = so_list[0]
                cpl = f"${so.commission_per_life:,.2f}/life" if so.commission_per_life else "n/a"
                lines.append(
                    f"- **[STEVE ONLY — NEVER IN OUTREACH]:** PY{so.form_year} Sch A broker comm=${so.broker_commission_amt:,}, "
                    f"fees=${so.broker_fees_amt:,} ({cpl}). {so.executive_disability_note}".strip()
                )
            lines.append("")

    if partners:
        lines.append("## Referral Partners (401(k) Schedule C — National Recordkeepers Excluded)")
        lines.append("")
        for p in partners:
            ca_warn = " **[CA §1724: NO REFERRAL FEES OR GIFTS — CA ATTORNEY]**" if p.is_ca_attorney else ""
            lines.append(
                f"- **{p.name}** ({p.category.upper()}, {p.state or 'N/A'}) — serves **{p.employer_count}** target employers{ca_warn}"
            )
        lines.append("")

    return "\n".join(lines)


def export_digest_csv(briefs: list[AccountBrief], out_path: Path) -> Path:
    """Export Monday digest batch to CSV (v1 delivery before HubSpot seat)."""
    fieldnames = [
        "tier",
        "universe",
        "employer_name",
        "ein",
        "city",
        "state",
        "naics",
        "participants",
        "renewal_date",
        "renewal_date_status",
        "fit",
        "timing",
        "reach",
        "priority_points",
        "triggers",
        "contact_name",
        "contact_persona",
        "contact_email",
        "contact_email_verified",
        "contact_phone",
        "email_lane",
        "email_subject",
        "email_body",
        "linkedin_note",
        "how_we_met",
        "ledger_ids",
    ]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames)
        w.writeheader()
        for b in briefs:
            primary_c = next((c for c in b.contacts if c.persona == "hr"), None) or (b.contacts[0] if b.contacts else None)
            email_pair = next(((d, v) for d, v in b.drafts if d.channel == "email"), None)
            li_pair = next(((d, v) for d, v in b.drafts if d.channel == "linkedin"), None)
            w.writerow(
                {
                    "tier": b.qualification.tier.value,
                    "universe": b.employer.universe.value,
                    "employer_name": b.employer.name,
                    "ein": b.employer.ein,
                    "city": b.employer.city,
                    "state": b.employer.state,
                    "naics": b.employer.naics,
                    "participants": b.plan.participants if b.plan else "",
                    "renewal_date": b.plan.renewal_date.isoformat() if b.plan and b.plan.renewal_date else "",
                    "renewal_date_status": b.plan.renewal_date_status.value if b.plan else "unknown",
                    "fit": b.qualification.fit.value,
                    "timing": b.qualification.timing.value,
                    "reach": b.qualification.reach.value,
                    "priority_points": b.qualification.priority_points,
                    "triggers": "; ".join(b.qualification.triggers),
                    "contact_name": primary_c.name if primary_c else "",
                    "contact_persona": primary_c.persona if primary_c else "",
                    "contact_email": primary_c.email if primary_c else "",
                    "contact_email_verified": primary_c.email_verified if primary_c else False,
                    "contact_phone": primary_c.phone if primary_c else b.employer.phone,
                    "email_lane": email_pair[1].lane.value if email_pair else "",
                    "email_subject": email_pair[0].subject if email_pair else "",
                    "email_body": " ".join(s.text for s in email_pair[1].kept_sentences) if email_pair else "",
                    "linkedin_note": " ".join(s.text for s in li_pair[1].kept_sentences) if li_pair else "",
                    "how_we_met": "Outbound_Pipeline_5500",
                    "ledger_ids": "; ".join(r.id for r in b.ledger_rows[:5]),
                }
            )
    return out_path
