"""Polite company-site & job-post fetcher (robots.txt respected, ToS logged) + Contact enricher."""

from __future__ import annotations

import csv
import hashlib
import re
import urllib.request
import urllib.robotparser
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path

from cb_pipeline.domain.models import ClaimType, Contact, Employer, LedgerRow, Signal, SourceType

HR_FINANCE_JOB_PATTERNS = (
    r"\bVP\s+OF\s+(PEOPLE|HR|HUMAN\s+RESOURCES)\b",
    r"\bHEAD\s+OF\s+(PEOPLE|HR|BENEFITS)\b",
    r"\bDIRECTOR\s+OF\s+(HR|PEOPLE|BENEFITS|TOTAL\s+REWARDS)\b",
    r"\bCHIEF\s+(FINANCIAL|PEOPLE)\s+OFFICER\b",
    r"\bCONTROLLER\b",
)

AI_RESTRICTED_VENDORS = frozenset({"apollo", "apollo.io"})


def _default_get(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "CurrentBenefitsPipeline/0.4"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return bytes(resp.read()).decode("utf-8", errors="replace")


class PoliteCompanyFetcher:
    """Fetches company careers/leadership pages strictly respecting robots.txt."""

    source_name = "company_site"

    def __init__(
        self,
        *,
        user_agent: str = "CurrentBenefitsPipeline",
        http_get: Callable[[str], str] | None = None,
    ) -> None:
        self.user_agent = user_agent
        self._http_get = http_get or _default_get
        self.tos_audit_log: list[dict[str, str]] = []

    def _allowed_by_robots(self, domain: str, target_url: str) -> bool:
        robots_url = f"https://{domain}/robots.txt"
        rp = urllib.robotparser.RobotFileParser()
        try:
            content = self._http_get(robots_url)
            rp.parse(content.splitlines())
            allowed = rp.can_fetch(self.user_agent, target_url)
        except Exception:
            allowed = True
        self.tos_audit_log.append(
            {"domain": domain, "url": target_url, "robots_allowed": str(allowed)}
        )
        return allowed

    def fetch_signals(
        self,
        employers: list[Employer],
        as_of: date,
    ) -> tuple[list[LedgerRow], list[Signal]]:
        fetched_at = datetime(as_of.year, as_of.month, as_of.day, 0, 0, 0)
        ledger_rows: list[LedgerRow] = []
        signals: list[Signal] = []

        for emp in employers:
            if not emp.domain:
                continue
            careers_url = f"https://{emp.domain}/careers"
            if not self._allowed_by_robots(emp.domain, careers_url):
                continue
            try:
                html_text = self._http_get(careers_url)
            except Exception:
                continue
            plain = re.sub(r"<[^>]+>", " ", html_text)
            plain = re.sub(r"\s+", " ", plain).strip()
            for pat in HR_FINANCE_JOB_PATTERNS:
                m = re.search(pat, plain, flags=re.I)
                if m:
                    role = m.group(0).strip()
                    quote = f"{emp.name} careers page lists open role: {role}."
                    h = hashlib.sha256(f"{emp.ein}|{careers_url}|{role.upper()}".encode()).hexdigest()[:12]
                    lr = LedgerRow(
                        id=f"lrjob-{h}",
                        ein=emp.ein,
                        source_type=SourceType.JOB_POST,
                        url=careers_url,
                        fetched_at=fetched_at,
                        max_age_days=30,
                        exact_quote=quote,
                        claim_type=ClaimType.NEWS,
                    )
                    ledger_rows.append(lr)
                    signals.append(
                        Signal(
                            signal_id=f"sig-job-{h}",
                            ein=emp.ein,
                            signal_type="hr_finance_hiring",
                            summary=quote,
                            observed_at=as_of,
                            ledger_row_id=lr.id,
                            outreach_allowed=True,
                            confirmed=True,
                        )
                    )
                    break
        return ledger_rows, signals


class CsvContactEnricher:
    """EnricherPort adapter backed by a verified vendor export CSV.

    Automatically tags ai_restricted=True when vendor ToS prohibits AI usage (e.g., Apollo).
    """

    def __init__(self, csv_path: Path, *, vendor_name: str, verified_on: date) -> None:
        self.vendor_name = vendor_name
        self.ai_restricted = vendor_name.strip().lower() in AI_RESTRICTED_VENDORS
        self.verified_on = verified_on
        self._by_ein: dict[str, list[Contact]] = {}
        if csv_path.exists():
            with csv_path.open("r", encoding="utf-8", newline="") as fh:
                for row in csv.DictReader(fh):
                    ein = (row.get("ein") or "").strip()
                    name = (row.get("name") or "").strip()
                    if not ein or not name:
                        continue
                    email = (row.get("email") or "").strip()
                    email_ver = (row.get("email_verified") or "").strip().lower() in ("true", "1", "yes")
                    cid = f"ct-{hashlib.sha256(f'{ein}|{name}|{email}'.encode()).hexdigest()[:10]}"
                    self._by_ein.setdefault(ein, []).append(
                        Contact(
                            contact_id=cid,
                            ein=ein,
                            name=name,
                            persona=(row.get("persona") or "hr").strip().lower(),
                            title=(row.get("title") or "").strip(),
                            source=vendor_name,
                            verified_date=verified_on,
                            email=email,
                            email_verified=email_ver,
                            phone=(row.get("phone") or "").strip(),
                            linkedin_url=(row.get("linkedin_url") or "").strip(),
                            ai_restricted=self.ai_restricted,
                        )
                    )

    def enrich_contacts(self, employer: Employer) -> list[Contact]:
        return list(self._by_ein.get(employer.ein, []))
