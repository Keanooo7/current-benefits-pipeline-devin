"""Unit tests for Slice 4: EDGAR, News/RSS, polite web fetcher & AI-restricted enricher."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from cb_pipeline.domain.models import Employer, Universe
from cb_pipeline.sources import (
    CsvContactEnricher,
    EdgarSource,
    PoliteCompanyFetcher,
    RssNewsSource,
    is_excluded_spv_or_fund,
)


def _emp(name: str = "PACIFIC BIOTECH INC", domain: str = "pacificbiotech.com") -> Employer:
    return Employer(
        ein="111111111",
        name=name,
        universe=Universe.A_HEALTH_FILER,
        geo="SoCal",
        city="SAN DIEGO",
        state="CA",
        zip_code="92121",
        naics="541714",
        phone="8585550199",
        source_date=date(2026, 11, 2),
        domain=domain,
    )


def test_edgar_requires_contact_email_and_filters_spvs() -> None:
    with pytest.raises(ValueError, match="contact email"):
        EdgarSource("invalid-no-at")

    assert is_excluded_spv_or_fund("ALPHA VENTURE PARTNERS FUND LP") is True
    assert is_excluded_spv_or_fund("PACIFIC BIOTECH INC", "Biotechnology") is False

    seen_headers: list[dict[str, str]] = []

    def fake_get(url: str, headers: dict[str, str]) -> str:
        seen_headers.append(headers)
        return json.dumps({
            "hits": {
                "hits": [
                    {"_source": {"display_names": ["ALPHA FUND LP"], "form": "D", "file_date": "2026-11-10"}},
                    {"_source": {"display_names": ["PACIFIC BIOTECH INC"], "form": "D", "file_date": "2026-11-10", "url": "https://sec.gov/d/1"}},
                ]
            }
        })

    src = EdgarSource("ops@currentbenefits.com", min_interval_sec=0.0, http_get=fake_get)
    lrs, sigs = src.fetch_signals([_emp()], date(2026, 11, 30))
    assert len(sigs) == 1
    assert sigs[0].signal_type == "funding"
    assert len(lrs) == 1
    assert "ops@currentbenefits.com" in seen_headers[0]["User-Agent"]


def test_rss_news_marks_warn_headlines_not_outreach_allowed() -> None:
    rss = """<rss><channel>
      <item><title>Pacific Biotech raises $25M Series B funding</title><link>https://news/1</link><description>Growth round</description></item>
      <item><title>Pacific Biotech files CA WARN notice for layoff</title><link>https://news/2</link><description>Workforce reduction</description></item>
    </channel></rss>"""
    src = RssNewsSource(["https://feed.test/rss"], http_get=lambda _: rss)
    lrs, sigs = src.fetch_signals([_emp()], date(2026, 11, 30))
    assert len(sigs) == 2
    by_type = {s.signal_type: s for s in sigs}
    assert by_type["funding"].outreach_allowed is True
    assert by_type["warn_internal"].outreach_allowed is False


def test_polite_fetcher_respects_robots_txt_and_logs_tos() -> None:
    def blocked_get(url: str) -> str:
        if url.endswith("/robots.txt"):
            return "User-agent: *\nDisallow: /careers\n"
        raise AssertionError("Should never fetch disallowed /careers")

    fetcher = PoliteCompanyFetcher(http_get=blocked_get)
    lrs, sigs = fetcher.fetch_signals([_emp()], date(2026, 11, 30))
    assert lrs == [] and sigs == []
    assert fetcher.tos_audit_log[0]["robots_allowed"] == "False"

    def allowed_get(url: str) -> str:
        if url.endswith("/robots.txt"):
            return "User-agent: *\nAllow: /\n"
        return "<html><body>We are hiring a Head of People in San Diego!</body></html>"

    fetcher2 = PoliteCompanyFetcher(http_get=allowed_get)
    lrs2, sigs2 = fetcher2.fetch_signals([_emp()], date(2026, 11, 30))
    assert len(sigs2) == 1 and sigs2[0].signal_type == "hr_finance_hiring"
    assert lrs2[0].max_age_days == 30


def test_apollo_enricher_flags_ai_restricted(tmp_path: Path) -> None:
    p = tmp_path / "apollo.csv"
    p.write_text(
        "ein,name,persona,title,email,email_verified,phone\n"
        "111111111,Sarah Chen,hr,VP People,sarah@pacificbiotech.com,true,8585550101\n",
        encoding="utf-8",
    )
    enricher = CsvContactEnricher(p, vendor_name="Apollo", verified_on=date(2026, 11, 30))
    contacts = enricher.enrich_contacts(_emp())
    assert len(contacts) == 1
    assert contacts[0].ai_restricted is True
    assert contacts[0].email_verified is True
