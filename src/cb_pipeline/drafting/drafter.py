"""Ledger-only outreach drafter (SPEC-01 §7, §9, §11, §13).

PHYSICAL ISOLATION INVARIANT:
- MUST NEVER import or reference broker-pay / internal-only stores (enforced by tests/boundary).
- Vendor contacts with ai_restricted=True (e.g., Apollo) NEVER enter LLM prompts.
"""

from __future__ import annotations

from dataclasses import dataclass

from cb_pipeline.domain.models import (
    Contact,
    DraftMessage,
    DraftSentence,
    Employer,
    LedgerRow,
    Plan,
    Signal,
    SourceType,
    Universe,
)


@dataclass(frozen=True)
class FooterConfig:
    sender_name: str = "Steve Mezei"
    sender_title: str = "Founder, Current Benefits Insurance Services"
    ca_license: str = "CA Lic. #0A00000"  # Replace with Steve's verified CA license at kickoff
    ut_license: str = "UT Lic. #345783"
    include_ut_on_utah: bool = False
    business_address: str = "Current Benefits Insurance Services, Irvine, CA 92618"
    phone: str = "888-860-3569"


def round_count(n: int) -> int:
    if n < 200:
        return int(round(n / 10.0) * 10)
    return int(round(n / 25.0) * 25)


def build_email_footer(recipient_state: str, cfg: FooterConfig = FooterConfig()) -> str:
    """Build Cal. Ins. Code §1725.5(c) & CAN-SPAM compliant footer.

    License number sits on the line immediately below Steve's name/title in matching text size.
    """
    lic_line = cfg.ca_license
    if cfg.include_ut_on_utah and recipient_state.upper() == "UT" and cfg.ut_license:
        lic_line = f"{cfg.ca_license} | {cfg.ut_license}"
    return (
        f"{cfg.sender_name}, {cfg.sender_title}\n"
        f"{lic_line}\n"
        f"{cfg.business_address} | {cfg.phone}\n"
        "To opt out of future emails, reply STOP and we will remove your organization within 10 business days."
    )


def sanitize_contact_for_ai(contact: Contact) -> dict[str, str]:
    """Strip PII/fields when vendor ToS bars AI use (e.g. Apollo, SPEC-01 §13)."""
    if contact.ai_restricted:
        return {"name": "[Recipient]", "title": "", "persona": contact.persona}
    return {"name": contact.name, "title": contact.title, "persona": contact.persona}


def _first_name(contact: Contact) -> str:
    parts = contact.name.strip().split()
    return parts[0].title() if parts else "there"


def _find_row(rows: list[LedgerRow], stype: SourceType, form_year: int | None = None) -> LedgerRow | None:
    if form_year is not None:
        exact = next((r for r in rows if r.source_type == stype and r.form_year == form_year), None)
        if exact is not None:
            return exact
    return next((r for r in rows if r.source_type == stype), None)


def draft_outreach_sequence(
    employer: Employer,
    plan: Plan | None,
    contact: Contact,
    ledger_rows: list[LedgerRow],
    signals: list[Signal],
    *,
    footer_cfg: FooterConfig = FooterConfig(),
    linkedin_premium: bool = False,
) -> list[DraftMessage]:
    """Generate Day 0 LinkedIn note, Day +7 Email, and Day +14 Call opener strictly from LedgerRows."""
    fname = _first_name(contact)
    outreach_sigs = [s for s in signals if s.outreach_allowed and s.confirmed]
    lr_by_id = {r.id: r for r in ledger_rows}

    # Pick primary trigger row + matching-year 5500 row
    trigger_sig = outreach_sigs[0] if outreach_sigs else None
    trigger_row = lr_by_id.get(trigger_sig.ledger_row_id) if trigger_sig else None
    target_fy = plan.form_year if plan else None
    dol_row = (
        _find_row(ledger_rows, SourceType.FORM_5500, target_fy)
        or _find_row(ledger_rows, SourceType.FORM_5500_SF, target_fy)
        or _find_row(ledger_rows, SourceType.SCHEDULE_A, target_fy)
    )

    # Build grounded trigger / opener sentence
    if trigger_sig and trigger_row and trigger_sig.signal_type == "health_net_exit" and trigger_row.form_year:
        opener = DraftSentence(
            text=(
                f"{employer.name}'s {trigger_row.form_year} Schedule A lists Health Net coverage, "
                "and I put together a short one-pager on how underwriters are viewing groups like yours ahead of renewal."
            ),
            ledger_row_ids=(trigger_row.id,),
        )
        subject = f"{employer.name} {trigger_row.form_year} benefits snapshot"
    elif trigger_sig and trigger_row:
        opener = DraftSentence(
            text=f"Noticed the update for {employer.name}: {trigger_row.exact_quote}",
            ledger_row_ids=(trigger_row.id,),
        )
        subject = f"{employer.name} benefits planning note"
    elif dol_row and plan and plan.participants:
        approx = round_count(plan.participants)
        if employer.universe == Universe.B_UNDER_100:
            opener = DraftSentence(
                text=(
                    f"{employer.name}'s {plan.form_year} retirement filing shows about {approx} active participants; "
                    "I share a concise benefits planning snapshot for growing teams."
                ),
                ledger_row_ids=(dol_row.id,),
            )
            subject = f"{employer.name} growing-team benefits snapshot"
        else:
            opener = DraftSentence(
                text=(
                    f"{employer.name}'s {plan.form_year} plan filing shows about {approx} active participants, "
                    "and I put together a one-page peer snapshot on how underwriters view groups like yours."
                ),
                ledger_row_ids=(dol_row.id,),
            )
            subject = f"{employer.name} {plan.form_year} benefits snapshot"
    elif dol_row:
        opener = DraftSentence(
            text=f"Reviewed {employer.name}'s public filing ({dol_row.exact_quote}).",
            ledger_row_ids=(dol_row.id,),
        )
        subject = f"{employer.name} benefits snapshot"
    else:
        return []

    # 1. Day 0 LinkedIn note (<=200 chars free, <=300 Premium; leads with trigger)
    li_limit = 300 if linkedin_premium else 200
    li_raw = f"Hi {fname} — {opener.text} Happy to share the one-pager. Steve"
    if len(li_raw) > li_limit:
        # Shorten cleanly while keeping the cited fact & form year intact
        if dol_row and plan and plan.participants:
            approx = round_count(plan.participants)
            li_raw = (
                f"Hi {fname} — {employer.name}'s {plan.form_year} filing shows ~{approx} participants. "
                "Wrote a short note on how underwriters view groups like yours. Happy to send. Steve"
            )[:li_limit]
            li_sent = DraftSentence(text=li_raw, ledger_row_ids=(dol_row.id,))
        else:
            li_sent = DraftSentence(text=li_raw[:li_limit], ledger_row_ids=opener.ledger_row_ids)
    else:
        li_sent = DraftSentence(text=li_raw, ledger_row_ids=opener.ledger_row_ids)

    li_draft = DraftMessage(
        ein=employer.ein,
        contact_id=contact.contact_id,
        channel="linkedin",
        subject="",
        sentences=(li_sent,),
        recipient_state=employer.state,
    )

    # 2. Day +7 Email with compliant footer
    email_sentences: list[DraftSentence] = [opener]
    if dol_row and dol_row.id not in opener.ledger_row_ids and plan and plan.participants:
        approx = round_count(plan.participants)
        email_sentences.append(
            DraftSentence(
                text=f"Your {plan.form_year} filing shows about {approx} active participants.",
                ledger_row_ids=(dol_row.id,),
            )
        )
    email_draft = DraftMessage(
        ein=employer.ein,
        contact_id=contact.contact_id,
        channel="email",
        subject=subject,
        sentences=tuple(email_sentences),
        footer=build_email_footer(employer.state, footer_cfg),
        recipient_state=employer.state,
    )

    # 3. Day +14 Call opener
    call_draft = DraftMessage(
        ein=employer.ein,
        contact_id=contact.contact_id,
        channel="call_opener",
        subject="",
        sentences=(opener,),
        recipient_state=employer.state,
    )

    return [li_draft, email_draft, call_draft]
