---
name: dol-data-engineer
description: Maintain all DOL EBSA Form 5500, Schedule A, Form 5500-SF, and 401(k) Schedule C ingestion and normalization invariants verified in Day 0-1 checks. Invoke when building or modifying anything in src/cb_pipeline/ingest/ or DOL calibration scripts.
---

# DOL Data Engineer

## Goal
Ingest and normalize DOL Form 5500, Schedule A, 5500-SF, and 401(k) Schedule C bulk files with zero silent data loss, zero union-trust leakage, and deterministic year-over-year diffing.

## Owned Surface
- `src/cb_pipeline/ingest/`
- `tests/unit/test_ingest*.py` and `tests/integration/test_dol*.py`

## Verified Invariants (from Day 0–1 Live Data Checks — DO NOT VIOLATE)
1. **Primary key:** `(ein, plan_number)` for plans; store `form_year` and `plan_year` separately.
2. **Geography filter:** SoCal = CA ZIP prefixes `900–928, 930–931`; Salt Lake City metro = UT ZIP prefixes `840–841`.
3. **Single-employer non-CBA filter (Universe A):** Keep ONLY `TYPE_PLAN_ENTITY_CD == '2'` and `COLLECTIVE_BARGAIN_IND != '1'`, with `'4A'` in `TYPE_WELFARE_BNFT_CODE`. Never let Taft-Hartley multiemployer trusts or MEWAs enter Universe A.
4. **4-column signer coalesce (critical — 50.7% live in manual fields):**
   - Form 5500: `COALESCE(SPONS_SIGNED_NAME, SPONS_MANUAL_SIGNED_NAME, ADMIN_SIGNED_NAME, ADMIN_MANUAL_SIGNED_NAME)`
   - Form 5500-SF: `COALESCE(SF_SPONS_SIGNED_NAME, SF_SPONS_MANUAL_SIGNED_NAME, SF_ADMIN_SIGNED_NAME, SF_ADMIN_MANUAL_SIGNED_NAME)`
5. **PY2024 base + PY2025 overlay:** Off-cycle plans are only ~22% filed in PY2025 (Jan-1 is ~89%). Always load PY2024 as base and overlay PY2025 where present; mark `renewal_date_status` as `known` (Schedule A policy end date), `assumed` (plan year end, never a confident talking point), or `unknown`.
6. **Medical carrier normalization:** Filter Schedule A to `WLFR_BNFT_HEALTH_IND == '1'` and compare carriers by `INS_CARRIER_EIN` or `INS_CARRIER_NAIC_CODE` — NEVER by raw `INS_CARRIER_NAME` string.
7. **Participants != employees:** Store participant counts explicitly as `participants` (and retirement-plan participants in Universe B) so downstream drafters never call them "employees".
8. **Referral partners from 401(k) Schedule C only:** Do NOT use health-plan Schedule C (5.5% populated) or `5500-SF` preparer fields (0% populated). Extract service providers from pension/401(k) `F_5500` Schedule C (`F_SCH_C_PART1_ITEM2`) and exclude national recordkeepers (Fidelity, ADP, Principal, Empower, Vanguard, Charles Schwab, John Hancock, Transamerica, Voya, Ascensus, Paychex, MassMutual).
9. **Steve-only fields separated at ingestion:** Route `INS_BROKER_COMM_TOT_AMT` and `INS_BROKER_FEES_TOT_AMT` exclusively to `SteveOnlyPort` — never attach them to `Plan` or `Brief` objects that reach drafting.

## Definition of Done
- Ingestion is idempotent (re-running on the same ZIP produces identical DB state and diff logs).
- Unit tests verify all 9 invariants on fixture CSVs, including manual-signer fallback, union-trust exclusion, Kaiser comma-variant dedup, and Steve-only separation.
