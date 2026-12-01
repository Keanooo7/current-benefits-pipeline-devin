"""Deterministic claim verifier, LLM wider-than-quote checker & Green/Amber/Red router.

SPEC-01 v0.4 §9–§11, §14. ZERO direct I/O; depends only on domain/ and ports/.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date

from cb_pipeline.domain.models import (
    ClaimType,
    Contact,
    DraftMessage,
    DraftSentence,
    LedgerRow,
    ReviewLane,
    SourceType,
    VerificationResult,
)
from cb_pipeline.ports import LLMPort

BANNED_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\b(broker\s+commission|broker\s+fee|broker\s+pay|commission\s+of\s+\$)\b", "banned_topic:broker_pay"),
    (r"\b(guarantee[ds]?\s+(lower\s+)?rates?|guaranteed\s+savings|rate\s+promise)\b", "banned_topic:rate_promise"),
    (r"\b(current\s+broker\s+is\s+(failing|overcharging)|incumbent\s+is\s+overcharging)\b", "banned_topic:incumbent_criticism"),
    (r"\b(warn\s+notice|layoff|workforce\s+reduction|downsizing)\b", "banned_topic:warn_or_layoff"),
    (r"\b(edelman|1\.74%|sopro|j\.d\.\s*power)\b", "banned_topic:unapproved_statistic"),
    (r"\b(referral\s+fee|finder'?s\s+fee)\b", "banned_topic:referral_fee"),
)

DECEPTIVE_SUBJECT_RE = re.compile(r"^\s*(re|fwd|fw)\s*:", re.IGNORECASE)
NUMBER_RE = re.compile(r"\b\d+(?:,\d{3})*(?:\.\d+)?\b")
DOL_5500_TYPES = frozenset({SourceType.FORM_5500, SourceType.SCHEDULE_A, SourceType.FORM_5500_SF})


def round_participant_count(n: int) -> int:
    """SPEC-01 §10 rounding rule: nearest 10 below 200, nearest 25 at/above 200."""
    if n < 200:
        return int(round(n / 10.0) * 10)
    return int(round(n / 25.0) * 25)


def _extract_numbers(text: str) -> list[str]:
    return [m.replace(",", "") for m in NUMBER_RE.findall(text)]


def _allowed_numbers_from_quotes(rows: list[LedgerRow]) -> set[str]:
    allowed: set[str] = set()
    for row in rows:
        for num_str in _extract_numbers(row.exact_quote):
            allowed.add(num_str)
            if "." not in num_str:
                val = int(num_str)
                if 10 <= val <= 100000:
                    allowed.add(str(round_participant_count(val)))
        if row.form_year is not None:
            allowed.add(str(row.form_year))
    return allowed


def verify_sentence_code(
    sentence: DraftSentence,
    ledger_by_id: dict[str, LedgerRow],
    as_of: date,
) -> tuple[bool, str, bool]:
    """Deterministic code checks. Returns (passed, failure_reason, requires_red_lane)."""
    text = sentence.text.strip()
    if not text:
        return False, "empty_sentence", False

    # 1. Banned topics
    for pat, code in BANNED_PATTERNS:
        if re.search(pat, text, flags=re.IGNORECASE):
            return False, code, False

    # 2. Ledger provenance: no row ID -> sentence cut
    if not sentence.ledger_row_ids:
        return False, "missing_ledger_row_id", False

    cited: list[LedgerRow] = []
    for rid in sentence.ledger_row_ids:
        row = ledger_by_id.get(rid)
        if row is None:
            return False, f"unknown_ledger_row_id:{rid}", False
        age_days = (as_of - row.fetched_at.date()).days
        if age_days > row.max_age_days:
            return False, f"stale_source:{rid}:{age_days}d>{row.max_age_days}d", False
        cited.append(row)

    # 3. Primary-source & Red-lane check for deadlines / rules
    is_deadline_or_rule = sentence.contains_deadline_or_rule or any(
        r.claim_type in (ClaimType.DEADLINE, ClaimType.RULE) for r in cited
    )
    if is_deadline_or_rule and not all(r.is_primary_source for r in cited):
        return False, "deadline_or_rule_requires_primary_source", True

    # 4. Form 5500 specific rules: filing year beside figure + participants != employees
    dol_rows = [r for r in cited if r.source_type in DOL_5500_TYPES]
    if dol_rows:
        if re.search(r"\bemployees?\b", text, flags=re.IGNORECASE):
            if not any(re.search(r"\bemployees?\b", r.exact_quote, flags=re.IGNORECASE) for r in cited):
                return False, "5500_participants_called_employees", False
        # If sentence contains a numeric figure from a 5500 row, require form_year beside it
        nums_in_sent = _extract_numbers(text)
        expected_years = {str(r.form_year) for r in dol_rows if r.form_year is not None}
        if nums_in_sent and expected_years and not any(y in text for y in expected_years):
            return False, "missing_5500_filing_year", False

    # 5. Every number in sentence must appear in cited quotes (or valid rounded count)
    allowed_nums = _allowed_numbers_from_quotes(cited)
    for num in _extract_numbers(text):
        if num not in allowed_nums:
            return False, f"unquoted_number:{num}", False

    requires_red = is_deadline_or_rule or sentence.is_new_angle
    return True, "", requires_red


def verify_email_compliance(draft: DraftMessage) -> list[str]:
    """Check Cal. Ins. Code §1725.5(c) license placement & CAN-SPAM email rules."""
    if draft.channel != "email":
        return []
    errors: list[str] = []
    if DECEPTIVE_SUBJECT_RE.search(draft.subject or ""):
        errors.append("deceptive_subject_line")
    footer = draft.footer or ""
    lines = [ln.strip() for ln in footer.splitlines() if ln.strip()]
    if not re.search(r"CA\s+Lic(?:ense|\.)?\s*#?\s*[A-Z0-9]{5,}", footer, flags=re.IGNORECASE):
        errors.append("missing_ca_license_number")
    else:
        # §1725.5(c): license number must appear adjacent to or on the line below name/title
        name_idx = next((i for i, ln in enumerate(lines) if "steve" in ln.lower()), -1)
        lic_idx = next((i for i, ln in enumerate(lines) if re.search(r"CA\s+Lic", ln, re.I)), -1)
        if name_idx == -1 or lic_idx == -1 or abs(lic_idx - name_idx) > 2:
            errors.append("ca_license_not_adjacent_to_name_or_title")
    if not re.search(r"\b(opt[- ]?out|unsubscribe|reply\s+[\"']?stop[\"']?)\b", footer, flags=re.IGNORECASE):
        errors.append("missing_opt_out_line")
    if not re.search(r"\b\d{5}\b", footer):
        errors.append("missing_postal_address")
    return errors


def _should_sample_audit(draft: DraftMessage, sample_rate: float) -> bool:
    if sample_rate <= 0.0:
        return False
    digest = hashlib.sha256(f"{draft.ein}|{draft.contact_id}|{draft.channel}|{draft.subject}".encode()).hexdigest()
    bucket = int(digest[:8], 16) / float(0xFFFFFFFF)
    return bucket < sample_rate


def verify_draft(
    draft: DraftMessage,
    ledger_by_id: dict[str, LedgerRow],
    contact: Contact,
    *,
    as_of: date,
    llm: LLMPort | None = None,
    sample_rate: float = 0.10,
) -> VerificationResult:
    """Run deterministic code checks, optional LLM wider-than-quote check, and route Green/Amber/Red."""
    kept: list[DraftSentence] = []
    cut: list[tuple[str, str]] = []
    warnings: list[str] = []
    requires_red = False
    llm_flagged = False
    rationales: list[str] = []

    for sent in draft.sentences:
        ok, reason, red_flag = verify_sentence_code(sent, ledger_by_id, as_of)
        if not ok:
            cut.append((sent.text, reason))
            continue
        if red_flag:
            requires_red = True
        if llm is not None:
            quotes = [ledger_by_id[rid].exact_quote for rid in sent.ledger_row_ids if rid in ledger_by_id]
            is_wider, rationale = llm.check_wider_than_quote(sent.text, quotes)
            if rationale:
                rationales.append(rationale)
            if is_wider:
                llm_flagged = True
                warnings.append(f"llm_wider_than_quote:{rationale or 'flagged'}")
        kept.append(sent)

    # Channel-specific checks
    if draft.channel == "linkedin":
        total_len = len(" ".join(s.text for s in kept))
        if total_len > 300:
            warnings.append(f"linkedin_note_exceeds_300_chars:{total_len}")
    email_errors = verify_email_compliance(draft)
    for err in email_errors:
        warnings.append(f"email_compliance:{err}")

    if not kept or email_errors:
        lane = ReviewLane.RED
        passed = False
    elif requires_red:
        lane = ReviewLane.RED
        passed = True
    elif llm_flagged or (draft.channel == "email" and not contact.email_verified):
        lane = ReviewLane.AMBER
        passed = True
    else:
        lane = ReviewLane.GREEN
        passed = True

    return VerificationResult(
        passed=passed,
        lane=lane,
        kept_sentences=tuple(kept),
        cut_sentences=tuple(cut),
        warnings=tuple(warnings),
        sampled_for_audit=_should_sample_audit(draft, sample_rate),
        llm_rationale=" | ".join(rationales),
    )
