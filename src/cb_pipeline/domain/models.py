"""Pure domain models for SPEC-01 v0.4.

INVARIANT: This module MUST NOT import any I/O library (sqlite3, urllib, httpx,
requests, anthropic, etc.). It is frozen in Phase 0 and shared across all slices.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum


class Universe(str, Enum):
    A_HEALTH_FILER = "A"
    B_UNDER_100 = "B"


class RenewalDateStatus(str, Enum):
    KNOWN = "known"
    ASSUMED = "assumed"
    UNKNOWN = "unknown"


class ScoreLevel(str, Enum):
    HIGH = "High"
    MEDIUM = "Medium"
    LOW = "Low"
    UNKNOWN = "Unknown"


class Tier(str, Enum):
    A = "A"
    B = "B"
    C = "C"


class ReviewLane(str, Enum):
    GREEN = "Green"
    AMBER = "Amber"
    RED = "Red"


class SourceType(str, Enum):
    FORM_5500 = "form_5500"
    SCHEDULE_A = "schedule_a"
    SCHEDULE_C_401K = "schedule_c_401k"
    FORM_5500_SF = "form_5500_sf"
    SEC_EDGAR = "sec_edgar"
    NEWS = "news"
    JOB_POST = "job_post"
    COMPANY_SITE = "company_site"
    STATE_RECORD = "state_record"
    STATUTE_PRIMARY = "statute_primary"
    CARRIER_NOTICE = "carrier_notice"


class ClaimType(str, Enum):
    NUMBER = "number"
    DEADLINE = "deadline"
    RULE = "rule"
    PERSON = "person"
    NEWS = "news"


@dataclass(frozen=True)
class Employer:
    ein: str
    name: str
    universe: Universe
    geo: str  # "SoCal" | "SLC"
    city: str
    state: str
    zip_code: str
    naics: str
    phone: str
    source_date: date
    domain: str = ""
    size_basis: str = "5500_participants"
    hubspot_id: str | None = None
    do_not_contact: bool = False
    is_client: bool = False


@dataclass(frozen=True)
class CarrierContract:
    ein: str
    plan_number: str
    form_year: int
    carrier_id: str  # Normalized INS_CARRIER_EIN or NAIC code (never raw name)
    carrier_name: str
    is_health: bool
    is_stop_loss: bool
    persons_covered: int | None
    policy_from_date: date | None
    policy_to_date: date | None


@dataclass(frozen=True)
class Plan:
    ein: str
    plan_number: str
    form_year: int
    plan_year: int
    plan_name: str
    participants: int | None
    plan_year_begin_date: date | None
    renewal_date: date | None
    renewal_date_status: RenewalDateStatus
    signer_name: str
    signer_norm: str
    source_date: date
    is_health: bool = True
    has_stop_loss: bool = False
    carriers: tuple[CarrierContract, ...] = ()


@dataclass(frozen=True)
class Contact:
    contact_id: str
    ein: str
    name: str
    persona: str  # "finance" | "hr" | "signer_lead"
    title: str
    source: str
    verified_date: date | None
    email: str = ""
    email_verified: bool = False
    phone: str = ""
    linkedin_url: str = ""
    ai_restricted: bool = False  # True for vendors like Apollo whose ToS bars AI use
    opted_out: bool = False
    hubspot_id: str | None = None


@dataclass(frozen=True)
class ReferralPartner:
    partner_id: str
    name: str
    provider_ein: str
    category: str  # "cpa" | "tpa" | "advisor" | "attorney" | "network"
    state: str
    employer_count: int
    served_eins: tuple[str, ...]
    source: str
    source_date: date
    is_ca_attorney: bool = False  # Cal. Ins. Code §1724: strictly zero referral fees/gifts


@dataclass(frozen=True)
class LedgerRow:
    id: str
    ein: str
    source_type: SourceType
    url: str
    fetched_at: datetime
    max_age_days: int
    exact_quote: str
    claim_type: ClaimType
    form_year: int | None = None
    is_primary_source: bool = True


@dataclass(frozen=True)
class Signal:
    signal_id: str
    ein: str
    signal_type: str  # e.g. "health_net_exit", "headcount_swing", "medical_carrier_change", "funding", "new_exec", "hiring", "warn_internal"
    summary: str
    observed_at: date
    ledger_row_id: str
    outreach_allowed: bool = True  # False for WARN/layoff signals
    confirmed: bool = True


@dataclass(frozen=True)
class QualificationResult:
    ein: str
    tier: Tier
    fit: ScoreLevel
    fit_reason: str
    timing: ScoreLevel
    timing_reason: str
    reach: ScoreLevel
    reach_reason: str
    priority_points: int
    triggers: tuple[str, ...]
    signer_refresh_note: str | None = None
    in_cooldown: bool = False
    warn_penalty_applied: bool = False


@dataclass(frozen=True)
class DraftSentence:
    text: str
    ledger_row_ids: tuple[str, ...]
    contains_deadline_or_rule: bool = False
    is_new_angle: bool = False


@dataclass(frozen=True)
class DraftMessage:
    ein: str
    contact_id: str
    channel: str  # "linkedin" | "email" | "call_opener"
    subject: str
    sentences: tuple[DraftSentence, ...]
    footer: str = ""
    recipient_state: str = "CA"


@dataclass(frozen=True)
class VerificationResult:
    passed: bool
    lane: ReviewLane
    kept_sentences: tuple[DraftSentence, ...]
    cut_sentences: tuple[tuple[str, str], ...]  # (sentence_text, reason)
    warnings: tuple[str, ...]
    sampled_for_audit: bool = False
    llm_rationale: str = ""


@dataclass(frozen=True)
class AccountBrief:
    employer: Employer
    plan: Plan | None
    qualification: QualificationResult
    contacts: tuple[Contact, ...]
    signals: tuple[Signal, ...]
    ledger_rows: tuple[LedgerRow, ...]
    drafts: tuple[tuple[DraftMessage, VerificationResult], ...]
    stale_fields: tuple[str, ...] = ()
    peer_summary: str = ""
    meeting_discovery_questions: tuple[str, ...] = ()


@dataclass(frozen=True)
class SteveOnlyRecord:
    """Physically isolated table/record. NEVER passed to drafting/ or LLMs."""

    ein: str
    plan_number: str
    form_year: int
    broker_commission_amt: int
    broker_fees_amt: int
    commission_per_life: float | None
    executive_disability_note: str = ""


@dataclass(frozen=True)
class RunLogEntry:
    run_id: str
    stage: str
    started_at: datetime
    finished_at: datetime
    status: str  # "ok" | "error" | "alert"
    rows_processed: int = 0
    verifier_cut_rate: float = 0.0
    message: str = ""


@dataclass(frozen=True)
class WeeklyFunnel:
    week_start: date
    universe_a_count: int
    universe_b_count: int
    scored_count: int
    tier_a_count: int
    tier_b_count: int
    briefed_count: int
    verified_green: int
    verified_amber: int
    verified_red: int
    partners_surfaced: int
    notes: tuple[str, ...] = field(default_factory=tuple)
