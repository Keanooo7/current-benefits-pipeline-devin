"""External source & contact-enrichment adapters."""

from cb_pipeline.sources.edgar import EdgarSource, is_excluded_spv_or_fund
from cb_pipeline.sources.news_rss import RssNewsSource
from cb_pipeline.sources.web_fetcher import CsvContactEnricher, PoliteCompanyFetcher

__all__ = [
    "CsvContactEnricher",
    "EdgarSource",
    "PoliteCompanyFetcher",
    "RssNewsSource",
    "is_excluded_spv_or_fund",
]
