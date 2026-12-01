"""Hexagonal port interfaces (typing.Protocol).

All adapters implement these protocols; business logic depends ONLY on domain/ and ports/.
"""

from __future__ import annotations

from datetime import date
from typing import Protocol

from cb_pipeline.domain.models import (
    Contact,
    Employer,
    LedgerRow,
    Plan,
    ReferralPartner,
    RunLogEntry,
    Signal,
    SteveOnlyRecord,
)


class StoragePort(Protocol):
    """Main operational store (employers, plans, contacts, immutable ledger_rows, signals, runs)."""

    def upsert_employer(self, employer: Employer) -> None: ...
    def get_employer(self, ein: str) -> Employer | None: ...
    def list_employers(self, *, include_excluded: bool = False) -> list[Employer]: ...

    def upsert_plan(self, plan: Plan) -> None: ...
    def get_plans_for_employer(self, ein: str) -> list[Plan]: ...

    def upsert_contact(self, contact: Contact) -> None: ...
    def get_contacts_for_employer(self, ein: str) -> list[Contact]: ...
    def mark_account_opted_out(self, ein: str) -> int: ...

    def append_ledger_row(self, row: LedgerRow) -> None: ...
    def get_ledger_row(self, row_id: str) -> LedgerRow | None: ...
    def get_ledger_rows_for_employer(self, ein: str) -> list[LedgerRow]: ...

    def upsert_signal(self, signal: Signal) -> None: ...
    def get_signals_for_employer(self, ein: str) -> list[Signal]: ...

    def upsert_partner(self, partner: ReferralPartner) -> None: ...
    def list_partners(self, *, min_employers: int = 1) -> list[ReferralPartner]: ...

    def record_outreach_touch(self, ein: str, touched_on: date) -> None: ...
    def last_outreach_date(self, ein: str) -> date | None: ...

    def append_run_log(self, entry: RunLogEntry) -> None: ...
    def list_run_logs(self, limit: int = 20) -> list[RunLogEntry]: ...


class SteveOnlyPort(Protocol):
    """Physically separate store for broker pay & executive angles.

    NEVER injected into drafting/ or verification/.
    """

    def upsert_steve_only(self, record: SteveOnlyRecord) -> None: ...
    def get_steve_only(self, ein: str) -> list[SteveOnlyRecord]: ...


class SourcePort(Protocol):
    """External signal source adapter (SEC EDGAR, News/RSS, polite company-site fetcher)."""

    source_name: str

    def fetch_signals(self, employers: list[Employer], as_of: date) -> tuple[list[LedgerRow], list[Signal]]: ...


class EnricherPort(Protocol):
    """Contact enrichment adapter (must flag ai_restricted=True when vendor ToS bars AI use)."""

    vendor_name: str
    ai_restricted: bool

    def enrich_contacts(self, employer: Employer) -> list[Contact]: ...


class LLMPort(Protocol):
    """LLM adapter for wider-than-quote verification and draft generation."""

    def check_wider_than_quote(self, sentence: str, quotes: list[str]) -> tuple[bool, str]:
        """Return (is_wider_or_unsupported, rationale)."""
        ...

    def generate_draft_text(self, prompt: str) -> str: ...


class MailerPort(Protocol):
    """Delivery adapter for Monday digest email and ops alerts."""

    def send_email(self, to: str, subject: str, body_markdown: str, attachments: list[str] | None = None) -> None: ...
