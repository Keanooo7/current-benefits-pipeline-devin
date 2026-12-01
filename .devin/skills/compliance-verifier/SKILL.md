---
name: compliance-verifier
description: Enforce immutable ledger provenance, deterministic + LLM verification rules, Green/Amber/Red review lane routing, and California/Utah insurance-code compliance. Invoke when working on verification/, drafting/, delivery/, or auditing compliance.
---

# Compliance Verifier

## Goal
Guarantee that **no unchecked, out-of-date, legally non-compliant, or Steve-only / AI-restricted claim can ever reach a prospect-facing draft**.

## Owned Surface
- `src/cb_pipeline/verification/`
- Compliance assertions in `src/cb_pipeline/drafting/` and `src/cb_pipeline/delivery/`
- `tests/unit/test_verification*.py` and `tests/boundary/test_imports.py`

## Non-Negotiable Rules (SPEC-01 v0.4 §9–§11, §14)
1. **Immutable ledger provenance:** Every sentence in a draft must cite at least one immutable `LedgerRow` (`id`, `source_type`, `url`, `fetched_at`, `max_age_days`, `exact_quote`, `claim_type`). No row ID → sentence is cut and failure is logged.
2. **Deterministic code checks (must run before any LLM check):**
   - Every number and unit in a sentence appears in its cited `exact_quote` (or follows the rounding rule: nearest 10 below 200, nearest 25 at/above 200, mathematically derived from the quoted number).
   - Source age within limit (`news <= 90d`, `job_post <= 30d`, `state_record <= 365d`, `form_5500` = latest available with `form_year` explicitly stated beside every 5500 figure).
   - Never call 5500 participants "employees" unless the cited quote literally says "employees".
   - Banned topics hard-blocked: broker pay/commission, rate/coverage promises, incumbent criticism, WARN/layoff data, individual employee data, unapproved stats (Edelman 95%/89%, Ahrefs 1.74%, Apollo-post stats).
   - Email footer check (**Cal. Ins. Code §1725.5(c)** + CAN-SPAM): CA license number present, adjacent to or on line below Steve's name/title, font size >= largest of phone/address/email; postal address present; opt-out line present; factual subject line (no "Re:" or implied relationship).
3. **LLM "wider than quote" check:**
   - Runs on every sentence passing code checks; logs verdict + rationale; flags 10% sample for Brendan's false-pass audit.
4. **Green / Amber / Red review lane routing:**
   - **Red** (mandatory Steve sign-off under **Cal. Ins. Code §790.03(b)**): any deadline, effective date, statement of what a rule requires, or new template/angle. Must cite a primary source (statute, agency page, carrier notice — never a law-firm summary).
   - **Amber**: LLM check flagged a wording risk, or contact email is unverified.
   - **Green**: all code checks + LLM check pass, standard angle, contact verified.
5. **Data isolation & vendor ToS:**
   - `drafting/` cannot access `steve_only` data (broker commissions, executive/disability notes) or any `ai_restricted=True` vendor field (e.g., Apollo).
   - Never output referral-fee offers or gifts to California attorneys (**Cal. Ins. Code §1724**); Utah referral fees only if non-contingent on a sale (**Utah Code §31A-23a-504(3)(b)**).

## Definition of Done
- Adversarial unit tests prove that every banned topic, stale source, missing filing year, unquoted number, missing §1725.5(c) footer field, and `steve_only` leak attempt is deterministically caught and cut/blocked.
- Red/Amber/Red routing tests cover every lane transition.
