"""Ledger-only outreach drafter (physically isolated from broker-pay & AI-restricted vendor fields)."""

from cb_pipeline.drafting.drafter import (
    FooterConfig,
    build_email_footer,
    draft_outreach_sequence,
    sanitize_contact_for_ai,
)

__all__ = [
    "FooterConfig",
    "build_email_footer",
    "draft_outreach_sequence",
    "sanitize_contact_for_ai",
]
