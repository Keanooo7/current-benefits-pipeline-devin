"""RSS / Newsroom source adapter (including Health Net carrier notices & WARN isolation)."""

from __future__ import annotations

import hashlib
import re
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Callable
from datetime import date, datetime

from cb_pipeline.domain.models import ClaimType, Employer, LedgerRow, Signal, SourceType
from cb_pipeline.sources.edgar import normalize_company_token

WARN_KEYWORDS = ("LAYOFF", "WARN NOTICE", "WORKFORCE REDUCTION", "DOWNSIZING", "FURLOUGH")
FUNDING_KEYWORDS = ("SERIES A", "SERIES B", "SERIES C", "RAISES $", "FUNDING", "SEED ROUND")
EXEC_KEYWORDS = ("APPOINTS", "NAMES NEW CFO", "CHIEF FINANCIAL OFFICER", "VP OF PEOPLE", "CHIEF PEOPLE OFFICER", "HEAD OF HR")
MOVE_KEYWORDS = ("HEADQUARTERS", "NEW OFFICE", "RELOCATES", "EXPANDS OFFICE")


def _classify_headline(text: str) -> tuple[str, bool]:
    up = text.upper()
    if any(k in up for k in WARN_KEYWORDS):
        return "warn_internal", False  # SPEC-01 §6: NEVER used in outreach!
    if "HEALTH NET" in up:
        return "health_net_exit", True
    if any(k in up for k in FUNDING_KEYWORDS):
        return "funding", True
    if any(k in up for k in EXEC_KEYWORDS):
        return "new_exec", True
    if any(k in up for k in MOVE_KEYWORDS):
        return "office_move", True
    return "company_news", True


def _default_fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "CurrentBenefitsPipeline/0.4"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return bytes(resp.read()).decode("utf-8", errors="replace")


class RssNewsSource:
    """Parses RSS feeds and stores exact quotes in immutable LedgerRows at fetch time."""

    source_name = "news_rss"

    def __init__(
        self,
        feed_urls: list[str],
        *,
        http_get: Callable[[str], str] | None = None,
    ) -> None:
        self.feed_urls = feed_urls
        self._http_get = http_get or _default_fetch

    def fetch_signals(
        self,
        employers: list[Employer],
        as_of: date,
    ) -> tuple[list[LedgerRow], list[Signal]]:
        fetched_at = datetime(as_of.year, as_of.month, as_of.day, 0, 0, 0)
        emp_tokens = [(emp, normalize_company_token(emp.name)) for emp in employers]
        emp_tokens = [(e, tok) for e, tok in emp_tokens if len(tok) >= 4]

        ledger_rows: list[LedgerRow] = []
        signals: list[Signal] = []

        for feed_url in self.feed_urls:
            try:
                xml_text = self._http_get(feed_url)
                root = ET.fromstring(xml_text)
            except Exception:
                continue

            for item in root.findall(".//item"):
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or feed_url).strip()
                desc = (item.findtext("description") or "").strip()
                combined = f"{title} {desc}".strip()
                combined_up = normalize_company_token(combined)

                for emp, tok in emp_tokens:
                    if not re.search(rf"\b{re.escape(tok)}\b", combined_up):
                        continue
                    sig_type, outreach_ok = _classify_headline(combined)
                    quote = f"{title}" if len(title) >= 20 else combined[:280]
                    h = hashlib.sha256(f"{emp.ein}|{link}|{title}".encode()).hexdigest()[:12]
                    lr = LedgerRow(
                        id=f"lrnews-{h}",
                        ein=emp.ein,
                        source_type=SourceType.NEWS,
                        url=link,
                        fetched_at=fetched_at,
                        max_age_days=90,
                        exact_quote=quote,
                        claim_type=ClaimType.NEWS,
                    )
                    ledger_rows.append(lr)
                    signals.append(
                        Signal(
                            signal_id=f"sig-news-{h}",
                            ein=emp.ein,
                            signal_type=sig_type,
                            summary=quote,
                            observed_at=as_of,
                            ledger_row_id=lr.id,
                            outreach_allowed=outreach_ok,
                            confirmed=True,
                        )
                    )
        return ledger_rows, signals
