"""SEC EDGAR Form D / 8-K source adapter (SPEC-01 §4 P03)."""

from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import date, datetime

from cb_pipeline.domain.models import ClaimType, Employer, LedgerRow, Signal, SourceType

EXCLUDED_FUND_PATTERNS = (
    "POOLED INVESTMENT",
    "FUND LP",
    "FUND L.P.",
    "FUND LLC",
    "VENTURE PARTNERS",
    "CAPITAL PARTNERS",
    "REAL ESTATE FUND",
    "SPV",
    "REIT",
    "FEEDER FUND",
    "OPPORTUNITY FUND",
)


def is_excluded_spv_or_fund(entity_name: str, industry_group: str = "") -> bool:
    hay = f"{entity_name} {industry_group}".upper()
    return any(tok in hay for tok in EXCLUDED_FUND_PATTERNS)


def _default_get(url: str, headers: dict[str, str]) -> str:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return bytes(resp.read()).decode("utf-8", errors="replace")


class EdgarSource:
    """SEC EDGAR public adapter enforcing User-Agent contact email & <=10 req/s."""

    source_name = "sec_edgar"

    def __init__(
        self,
        contact_email: str,
        *,
        app_name: str = "CurrentBenefitsPipeline/0.4",
        min_interval_sec: float = 0.12,
        http_get: Callable[[str, dict[str, str]], str] | None = None,
    ) -> None:
        if "@" not in contact_email:
            raise ValueError("SEC EDGAR requires a contact email in User-Agent (SPEC-01 §4 P03)")
        self.user_agent = f"{app_name} ({contact_email})"
        self.min_interval_sec = min_interval_sec
        self._http_get = http_get or _default_get
        self._last_req = 0.0

    def _throttle(self) -> None:
        now = time.monotonic()
        wait = self.min_interval_sec - (now - self._last_req)
        if wait > 0:
            time.sleep(wait)
        self._last_req = time.monotonic()

    def fetch_signals(
        self,
        employers: list[Employer],
        as_of: date,
    ) -> tuple[list[LedgerRow], list[Signal]]:
        headers = {"User-Agent": self.user_agent, "Accept": "application/json"}
        ledger_rows: list[LedgerRow] = []
        signals: list[Signal] = []
        fetched_at = datetime(as_of.year, as_of.month, as_of.day, 0, 0, 0)

        for emp in employers:
            self._throttle()
            query = urllib.parse.quote(emp.name)
            url = f"https://efts.sec.gov/LATEST/search-index?q=%22{query}%22&forms=D,8-K"
            try:
                raw = self._http_get(url, headers)
                data = json.loads(raw)
            except Exception:
                continue

            hits = data.get("hits", {}).get("hits", [])
            for hit in hits[:3]:
                src = hit.get("_source", {})
                display = " ".join(src.get("display_names", [])) or emp.name
                ind = str(src.get("industry_group", ""))
                if is_excluded_spv_or_fund(display, ind):
                    continue
                form = str(src.get("form", "")).upper()
                file_date_s = str(src.get("file_date", ""))[:10]
                try:
                    obs = date.fromisoformat(file_date_s)
                except ValueError:
                    obs = as_of
                if (as_of - obs).days > 90:
                    continue
                filing_url = str(src.get("url") or url)
                sig_type = "funding" if form.startswith("D") else "new_exec"
                quote = f"SEC EDGAR {form} filed {obs.isoformat()} for {display}."
                h = hashlib.sha256(f"{emp.ein}|{form}|{obs.isoformat()}|{filing_url}".encode()).hexdigest()[:12]
                lr = LedgerRow(
                    id=f"lredg-{h}",
                    ein=emp.ein,
                    source_type=SourceType.SEC_EDGAR,
                    url=filing_url,
                    fetched_at=fetched_at,
                    max_age_days=90,
                    exact_quote=quote,
                    claim_type=ClaimType.NEWS,
                )
                ledger_rows.append(lr)
                signals.append(
                    Signal(
                        signal_id=f"sig-edg-{h}",
                        ein=emp.ein,
                        signal_type=sig_type,
                        summary=quote,
                        observed_at=obs,
                        ledger_row_id=lr.id,
                        outreach_allowed=True,
                        confirmed=True,
                    )
                )
        return ledger_rows, signals


def normalize_company_token(name: str) -> str:
    s = re.sub(r"\b(INC|LLC|LLP|CORP|CORPORATION|LTD|CO|LP|PC)\b\.?", "", name.upper())
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9 ]", " ", s)).strip()
